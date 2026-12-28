"""Jobs are committed individually, including validators and the full text index."""
import json
import re
import os
import shutil
from pathlib import Path
from urllib.parse import urlsplit,unquote
from contextlib import closing
from store import summarize, HOME, SITES, now, enqueue, shard, section, catalog, digest
from sources import IMB_FILES, Network, MIB, EXT, discover, extract, doc, clean, paragraphs
from index_works import STORE, AQ, EDITIONS, plain

import colecoes, fontes, store
DAY=86400
PERSONAL_MIB=256
VOLUMES={161:(1477,'Pr'),180:(1455,'I'),181:(1384,'I-II'),182:(1499,'II-II'),183:(1374,'III'),184:(1413,'IIISup')}
FILES={'etica.epub':'2023/04/A-etica-da-liberdade-Murray-N.-Rothbard.epub',
       'acao-pt.epub':'arquivos/acao-humana.epub','democracia.epub':'arquivos/deus-que-falhou.epub',
       'propriedade.epub':'2021/12/A-Economia-e-a-Etica-da-Proprie-HOPPE-Hans-Hermann.epub',
       'anatomia.pdf':'2021/10/A-anatomia-do-estado_new.pdf'}

def initialize(db,lib):
    site=lib['id']
    if db.execute("SELECT 1 FROM meta WHERE chave='fila'").fetchone():return
    with db:
        if site=='aq':
            for wid,(did,part) in VOLUMES.items():
                title='Suma Teológica · '+part
                url=AQ+'ST.'+part
                enqueue(db,url,'volume',title,'São Tomás de Aquino','pt',wid)
                version=json.loads((STORE/f'str{wid}').read_bytes())[0]
                db.execute("UPDATE fila SET papel='volume',ordem=?,titulo=?,versao=? WHERE url=?",
                           (wid,title,str(version),url))
                db.execute("UPDATE secoes SET origem=? WHERE livro=?",(url,title))
        elif site=='fc':
            enqueue(db,lib['origem'],'fc')
            enqueue(db,'https://freecapitalists.org/sitemaps/read.xml','capitulos')
            # Existing one-section links can be refreshed in place. Some EPUBs
            # have several chapters sharing a single link, so retain that edition.
            db.execute("""UPDATE fila SET papel='capitulo',proxima=? WHERE url LIKE '%/read/%'
                         AND url IN (SELECT url FROM secoes WHERE tipo IN ('HTML','Capítulo')
                         GROUP BY url HAVING count(*)=1)""",(now()+7*DAY,))
        elif site=='irb':
            enqueue(db,lib['origem'],site)
            for filename,tail in FILES.items():
                title,author,_=EDITIONS[filename]
                url='https://rothbardbrasil.com/wp-content/uploads/'+tail
                enqueue(db,url,'texto',title,author,'pt')
                db.execute("UPDATE secoes SET origem=? WHERE livro=?",(url,title))
                db.execute('UPDATE fila SET hash=?,proxima=? WHERE url=?',
                           (digest((STORE/filename).read_bytes()),now()+7*DAY,url))
        elif lib['tipo']!='pasta':
            enqueue(db,lib['origem'],site if site in SITES else lib['tipo'],lang=lib['idioma'])
        db.execute("DELETE FROM fila WHERE papel='legado' AND NOT EXISTS(SELECT 1 FROM secoes WHERE origem=fila.url)")
        db.execute("INSERT INTO meta VALUES('fila','1')")

def local_files(db,lib):
    if lib['origem'].startswith('/VICTORIQUE/ACERVO/'):raise ValueError('Execute ferramentas/realocar.py')
    root=Path(lib['origem'])
    if root.is_symlink() or not root.is_dir():raise ValueError('Pasta ausente')
    def fail(err):raise err
    with db:
        # Drop obsolete failed queue entries only when no indexed edition depends on them.
        for old in db.execute("""SELECT url FROM fila WHERE papel='local' AND verificado=0
                AND erro='Arquivo removido ou fora da pasta' AND NOT EXISTS
                (SELECT 1 FROM secoes WHERE origem=fila.url)""").fetchall():
            path=Path(unquote(urlsplit(old[0]).path))
            if path.is_relative_to(root) and not path.exists():
                db.execute("DELETE FROM fila WHERE url=?",old)
        for folder,dirs,files in os.walk(root,onerror=fail):
            dirs[:]=[n for n in dirs if not n.startswith('.') and not (Path(folder)/n).is_symlink()]
            for name in files:
                path=Path(folder)/name
                if name.startswith('.') or path.suffix.lower() not in EXT or path.is_symlink() or not path.is_file():continue
                author,sep,title=path.stem.partition(' - ')
                if not sep:title,author=author,''
                url=path.as_uri()
                enqueue(db,url,'local',title,author,lib['idioma'])
                stat=path.stat()
                stamp=f'{stat.st_size}-{stat.st_mtime_ns}'
                db.execute("""UPDATE fila SET proxima=0 WHERE url=? AND versao IS NOT ?
                              AND (tentativas=0 OR proxima<=?)""",(url,stamp,now()))

def volume(net,row):
    wid=row['ordem']
    raw,_=net.get('https://aquinas.cc/api/work/getStructure',payload={'wid':wid,'lang':'pt'})
    version,structure=json.loads(raw)
    if not version:raise ValueError('Estrutura indisponível')
    if str(version)==row['versao']:return None
    text,_=net.get('https://aquinas.cc/api/data/getCells',payload={'did':str(VOLUMES[wid][0]),'start':0,'len':-1})
    v,rows=json.loads(text)
    if version!=v or len(structure[0])!=len(rows):raise ValueError('Edições divergentes')
    return raw+text,{'version':str(version),'structure':structure,'rows':rows}

def update_volume(db,row,h):
    rows=h['rows']
    def flatten(x):
        if 'r' in x:yield x
        for child in x.get('c',[]):yield from flatten(child)
    nav=sorted(flatten(json.loads(h['structure'][1])),key=lambda x:x['i'])
    refs={x['i']:x['r'] for x in nav}
    starts=[x for x in nav if re.fullmatch(r'ST\.[^.]+\.Q\d+(?:\.A\d+)?',x['r'])]
    if row['ordem']==161:starts=[dict(i=0,r=nav[0]['r'],t='Prólogo')]
    if not starts:raise ValueError('Sem questões')
    question=''
    for i,x in enumerate(starts):
        ref=x['r']
        if ref.split('.')[1]!=VOLUMES[row['ordem']][1]:raise ValueError('Parte divergente')
        title=plain(x['t']) or ref
        if '.A' not in ref:question=title
        elif question:title=question+' · '+title
        lines=[]
        for j in range(x['i'],starts[i+1]['i'] if i+1<len(starts) else len(rows)):
            s=plain(rows[j][1] if rows[j] else '')
            if not s:continue
            role=refs.get(j,'').split('.')[-1]
            if role=='C':s='Resposta de Tomás — '+s
            elif role=='SC':s='Em sentido contrário — '+s
            elif role.startswith('Obj'):s='Objeção '+role[3:]+' — '+s
            elif role.startswith('Rep'):s='Resposta à objeção '+role[3:]+' — '+s
            lines.append(s)
        section(db,'aq',row['url'],row['titulo'],row['autor'],'pt','Artigo' if '.A' in ref else 'Questão',
                x['i'],title,'\n\n'.join(lines),AQ+ref,ref)

def obtain(lib,row,net):
    url=row['url']
    if row['papel']=='volume':return volume(net,row)
    if row['papel']!='local':return net.get(url,row)
    p=Path(unquote(urlsplit(url).path))
    if p.resolve()!=p or not p.is_relative_to(Path(lib['origem'])) or not p.is_file():
        raise ValueError('Arquivo removido ou fora da pasta')
    stat=p.stat()
    stamp=f'{stat.st_size}-{stat.st_mtime_ns}'
    if stamp==row['versao']:return None
    if stat.st_size>PERSONAL_MIB*MIB:raise ValueError(f'Arquivo maior que {PERSONAL_MIB} MiB')
    data=p.read_bytes()
    if p.stat().st_mtime_ns!=stat.st_mtime_ns:raise ValueError('Arquivo em edição')
    return data,{'version':stamp}

def replace_text(db,lib,row,data,headers,parsed=None):
    site,role,url=lib['id'],row['papel'],row['url']
    author,lang=row['autor'],row['idioma'] or lib['idioma']
    title=row['titulo']
    old=db.execute('SELECT count(*) FROM secoes WHERE origem=?',(url,)).fetchone()[0]
    license_record=db.execute("SELECT licenca FROM secoes WHERE origem=? AND licenca!='' LIMIT 1",(url,)).fetchone()
    if role in ("obra","volume","capitulo"):store.prepare(db,row)
    if role=='obra':colecoes.write(db,row,headers)
    elif role=='volume':
        update_volume(db,row,headers)
    elif role=='capitulo':
        tree=doc(data)
        heading=clean(tree.xpath('string(//h1)'))
        node=tree.xpath('//div[@class="chapter-body"]')
        if not node or not heading:raise ValueError('Capítulo não identificado')
        body=paragraphs(node[0])
        if len(body)<50:raise ValueError('Capítulo vazio')
        section(db,site,url,title,author,lang,'HTML',row['ordem'],heading,body,url,license=license_record[0] if license_record else '')
    else:
        if not title and (data.startswith((b'%PDF-',b'PK')) or url.lower().endswith(('.txt','.md'))):
            title=Path(unquote(urlsplit(url).path)).stem
        title,kind,parts=parsed or extract(data,url,headers.get('content-type',''),title)
        store.prepare(db,row)
        title=title or 'Sem título'
        if kind=='EPUB':
            from sources import publication
            try:fields=publication(data)
            except (ValueError,KeyError,AttributeError,TypeError):fields=None
            if fields:db.execute('INSERT OR REPLACE INTO campos VALUES(?,?,?,?,?,?)',(url,*fields))
        for seq,heading,body in parts:
            if not body or (kind=='HTML' and len(body)<40):continue
            section(db,site,url,title,author,lang,kind,seq,heading or title,body,
                    url+('#page='+str(seq) if kind=='PDF' else ''))
        if site not in SITES and site not in fontes.FEEDS:catalog(db,site,url,title,author,lang,note=kind)
    store.finish(db)
    count=db.execute('SELECT count(*) FROM secoes WHERE origem=?',(url,)).fetchone()[0]
    if not count or count<old*.7:raise ValueError('Extração vazia ou incompleta')

def process(db,lib,row,net,automatic=None):
    response=colecoes.fetch(db,row,net) if row['papel']=='obra' else obtain(lib,row,net)
    if automatic and row['papel'] in ('texto','local') and response and response[0].startswith(b'%PDF-') and digest(response[0])!=row['hash']:
        import pdf_jobs
        pdf_jobs.stage(lib['id'],row,*response)
        return None
    return complete(db,lib,row,response)

def complete(db,lib,row,response,parsed=None):
    role=row['papel']
    delay={**fontes.DELAY,'local':7*DAY,'obra':7*DAY,'volume':7*DAY,'texto':14*DAY,'capitulo':30*DAY,'ficha':14*DAY}.get(role,DAY)
    changed=False
    url=row['url']
    with db:
        if response is not None:
            data,headers=response
            fingerprint=digest(data)
            if fingerprint!=row['hash']:
                if role in fontes.ROLES:
                    fontes.handle(db,lib,row,data)
                    store.finish(db)
                elif role in ('obra','volume','texto','capitulo','local'):
                    replace_text(db,lib,row,data,headers,parsed)
                else:
                    discover(db,lib,row,data)
                if role=='texto' and lib['id']=='portal':
                    db.execute("""UPDATE fila SET papel='reserva' WHERE verificado=0 AND url!=?
                       AND url IN (SELECT principal FROM alternativas WHERE outra=?)
                       AND erro IN ('HTTP 404','HTTP 410','PDF incompleto')""",(url,url))
                changed=True
            db.execute('UPDATE fila SET hash=?,etag=?,modificado=?,versao=? WHERE url=?',
                       (fingerprint,headers.get('etag'),headers.get('last-modified'),headers.get('version'),url))
        elif not (row['hash'] or row['versao']):raise ValueError('Sem edição anterior')
        db.execute('UPDATE fila SET verificado=?,proxima=?,tentativas=0,erro=NULL WHERE url=?',
                   (now(),now()+delay,url))
        if role=='biblia':
            partial=db.execute("SELECT titulo FROM secoes WHERE origem=? AND titulo LIKE '%[lacunas:%'",(url,)).fetchone()
            if partial:
                db.execute("UPDATE fila SET erro=?,proxima=? WHERE url=?",(partial[0],now()+7*DAY,url))
    return changed

def describe(exc):
    if isinstance(exc,ValueError) and type(exc)==ValueError:return str(exc)[:180]
    return type(exc).__name__

def run(c,lib,limit,force=False,automatic=None,background=False):
    import ritmo,time
    ritmo.setup(c)
    started=time.monotonic()
    site=lib['id']
    with c:
        runid=c.execute('INSERT INTO execucoes(site,inicio) VALUES(?,?)',(site,now())).lastrowid
        c.execute("UPDATE bibliotecas SET estado='em andamento' WHERE id=?",(site,))
    done=same=failed=0
    detail=''
    network=None
    files=None
    try:
        with closing(shard(site)) as db:
            initialize(db,lib)
            if lib['tipo']=='pasta':local_files(db,lib)
            else:network=Network(lib['origem'])
            if network:
                config=c.execute('SELECT tarefas FROM limites WHERE site=?',(site,)).fetchone()
                hourly=config[0] if config else 12
                limit=min(limit,ritmo.remaining(c,site,hourly,now()))
            if limit and site in colecoes.CONNECTORS:
                try:colecoes.refresh(db,site,network,force)
                except Exception as exc:
                    failed+=1
                    detail=describe(exc)
            if force:
                with db:
                    db.execute("UPDATE fila SET proxima=0 WHERE papel NOT IN ('legado','reserva') AND (verificado>0 OR erro IS NOT NULL)")
            seen=set()
            while len(seen)<limit:
                if not c.execute('SELECT ativa FROM bibliotecas WHERE id=?',(site,)).fetchone()[0]:break
                if shutil.disk_usage(HOME).free<3*1024**3:
                    raise ValueError('Menos de 3 GiB livres. Coleta adiada')
                row=db.execute("""SELECT * FROM fila WHERE papel NOT IN ('legado','reserva') AND proxima<=?
                    ORDER BY CASE WHEN verificado=0 AND tentativas=0 THEN 0
                                  WHEN verificado=0 THEN 1 ELSE 2 END,
                             CASE WHEN papel IN ('fc','capitulos','irb','imb','la','ih','pagina','rss','sitemap') THEN 0
                                  WHEN papel IN ('cic','parte','irbhtml') THEN 1
                                  WHEN papel='autorportal' THEN 2
                                  WHEN papel='texto' THEN 1 ELSE 2 END,
                             proxima,verificado,rowid LIMIT 1""",(now(),)).fetchone()
                if not row or row['url'] in seen:break
                if network:
                    policy=c.execute('SELECT pausa FROM ritmo WHERE site=?',(site,)).fetchone()
                    if policy and policy[0]>now():break
                    ritmo.charge(c,site)
                seen.add(row['url'])
                try:
                    target=network
                    if site=='imb' and row['url'].startswith(IMB_FILES):
                        if files is None:files=Network(IMB_FILES)
                        target=files
                    outcome=process(db,lib,row,target,automatic or (background and row["papel"]=="local"))
                    if outcome is None:break
                    if outcome:done+=1
                    else:same+=1
                except Exception as e:
                    problem=describe(e)
                    if problem in ('HTTP 404','HTTP 410','BadZipFile','Extração vazia ou incompleta','PDF incompleto') and row['papel']=='texto' and not row['hash']:
                        if site=='irb':
                            with db:
                                if fontes.irb_fallback(db,row['titulo'],row['autor']):
                                    db.execute("UPDATE fila SET papel='reserva',erro=NULL WHERE url=?",(row['url'],))
                                    continue
                        fallback=db.execute('SELECT outra FROM alternativas WHERE principal=?',(row['url'],)).fetchone()
                        if fallback and site!='portal':
                            with db:
                                enqueue(db,fallback[0],'texto',row['titulo'],row['autor'],row['idioma'])
                                db.execute("UPDATE fila SET papel='reserva',erro=NULL,proxima=0 WHERE url=?",(row['url'],))
                            print(site,'· arquivo indisponível, tentando outra edição da ficha',flush=True)
                            continue
                    if site=='imb' and target is files and problem in ('HTTP 403','HTTP 429','HTTP 503'):
                        # The separate file host is unavailable. Keep the main catalog running.
                        until=now()+max(3600,files.retry_after)
                        with db:
                            db.execute("UPDATE fila SET proxima=max(proxima,?) WHERE url LIKE ?",(until,IMB_FILES+'%'))
                            db.execute("INSERT OR REPLACE INTO meta VALUES('arquivos_depois',?)",(str(until),))
                            db.execute("UPDATE fila SET erro=?,tentativas=tentativas+1 WHERE url=?",(problem,row['url']))
                        failed+=1
                        detail='Servidor de arquivos · '+problem
                        break
                    failed+=1
                    detail=problem
                    delay=min(7*DAY,3600*2**min(row['tentativas'],8))
                    if site=='portal' and problem in ('HTTP 404','HTTP 410','PDF incompleto','Arquivo excedeu o limite'):
                        delay=30*DAY
                    with db:
                        db.execute('UPDATE fila SET tentativas=tentativas+1,erro=?,proxima=? WHERE url=?',
                                   (detail,now()+delay,row['url']))
                    if detail in ('HTTP 429','HTTP 403','HTTP 503','ProxyError','ConnectError') or getattr(target,'retry_after',0) or failed>=3:break
            if done or not automatic:
                with db:summarize(db,site)
    except Exception as e:
        failed+=1
        detail=describe(e)
    finally:
        if network:network.close()
        if files:files.close()
    retry=getattr(network,'retry_after',0) if detail.startswith('Servidor de arquivos') else max(getattr(network,'retry_after',0),getattr(files,'retry_after',0))
    if automatic or retry or detail in ('HTTP 429','HTTP 403','HTTP 503'):
        ritmo.feedback(c,site,automatic or 12,time.monotonic()-started,detail,retry)
    state='parcial' if failed else 'ok'
    with c:
        c.execute('DELETE FROM execucoes WHERE site=? AND id NOT IN (SELECT id FROM execucoes WHERE site=? ORDER BY id DESC LIMIT 200)',(site,site))
        c.execute("UPDATE bibliotecas SET ultima=?,estado=? WHERE id=?",(now(),state,site))
        c.execute("UPDATE execucoes SET fim=?,alterados=?,inalterados=?,falhas=?,detalhe=? WHERE id=?",
                  (now(),done,same,failed,detail,runid))
    print(f'{site} · {done} atualizações · {same} sem alteração · {failed} falhas {detail}',flush=True)
    return failed
