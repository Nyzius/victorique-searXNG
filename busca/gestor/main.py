"""Gerência do acervo sem dependência do painel web."""
import argparse
import httpx
import fcntl
import os
import sqlite3
import sys
import time
from contextlib import closing,contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from store import summarize,registry,shard,migrate,verify,norm,HOME,ROOT,SITES,now
from sync import run,initialize
from sources import safe_url

@contextmanager
def exclusive():
    with (HOME/'gestor.lock').open('a') as stream:
        try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('Uma atualização já está em andamento')
        yield

def register(c,name,kind,path,language,prefix):
    name=' '.join(name.split())
    site=norm(name).replace(' ','-')[:48].strip('-')
    if not site or not site[0].isalpha() or site in (*SITES,'catalogo') or len(name)>120:
        raise ValueError('Escolha outro nome, começando por uma letra')
    if (HOME/(site+'.sqlite3')).exists():
        raise ValueError('Já existe um índice com este nome')
    if kind=='pasta':
        root=Path(path).expanduser().resolve(strict=True)
        if not root.is_dir() or root in (Path.home(),Path('/')) or HOME.is_relative_to(root):
            raise ValueError('Indique uma pasta exclusiva para livros')
        path=str(root)
    else:
        path=safe_url(path)
        if not prefix.startswith('/'):raise ValueError('O prefixo deve começar por /')
    if language not in ('pt','en','la','es','fr','de','it','outro'):
        raise ValueError('Use pt, en, la, es, fr, de, it ou outro')
    with c:
        c.execute('INSERT INTO bibliotecas(id,nome,tipo,origem,idioma,prefixo) VALUES(?,?,?,?,?,?)',
                  (site,name,kind,path,language,prefix))
    return site

def show(c,lib,detail=False):
    site=lib['id']
    state=lib['estado'] if lib['ativa'] else 'pausada'
    with closing(shard(site)) as db:
        # Aquinas has two distinct publications called "On the Soul".
        field='origem' if site=='aq' else 'livro'
        books,sections=db.execute(f'SELECT count(distinct {field}),count(*) FROM secoes').fetchone()
        queued,errors=db.execute("""SELECT count(*) FILTER(WHERE proxima<=?),
                    count(erro) FROM fila WHERE papel NOT IN ('legado','reserva')""",(now(),)).fetchone()
        records=c.execute('SELECT count(*) FROM catalogo WHERE site=?',(site,)).fetchone()[0]
        if state=='ok' and errors:state='pendências'
        print(f"{site} · {lib['nome']} · {state} · {records} fichas · {books} títulos · {sections} seções · {queued} na fila · {errors} erros")
        if detail:
            print(lib['tipo'],lib['origem'].partition('?')[0])
            for r in c.execute('SELECT * FROM execucoes WHERE site=? ORDER BY id DESC LIMIT 5',(site,)):
                date=time.strftime('%d/%m/%Y %H:%M',time.localtime(r['inicio']))
                print(date,'· atualizações',r['alterados'],'· falhas',r['falhas'],r['detalhe'] or '')
            for r in db.execute("SELECT url,erro FROM fila WHERE erro IS NOT NULL LIMIT 12"):
                print(r['url'].partition('?')[0],r['erro'])

def limite(c,lib,valor=None):
    if valor is not None:
        teto=720 if lib['id']=='fc' else 500
        if not 1<=valor<=teto:raise ValueError(f'Limite permitido de 1 a {teto}')
        with c:
            c.execute('INSERT OR REPLACE INTO limites(site,tarefas) VALUES(?,?)',(lib['id'],valor))
    row=c.execute('SELECT tarefas FROM limites WHERE site=?',(lib['id'],)).fetchone()
    return row[0] if row else (100 if lib['tipo']=='pasta' else 12)

def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(prog='acervo',description='Catálogo e índices locais de pesquisa')
    sub=parser.add_subparsers(dest='cmd',required=True)
    sub.add_parser('iniciar',help='Importar os índices publicados uma única vez')
    sub.add_parser('automatico',help='Processar a fila continuamente com limites por hora')
    sub.add_parser('dicionarios',help='Progresso dos dicionários offline por endereço único')
    sub.add_parser('listar',help='Mostrar bibliotecas, filas e contagens')
    for cmd in ['pausar','retomar','estado','verificar','atualizar']:
        p=sub.add_parser(cmd)
        p.add_argument('id',nargs='?' if cmd in ('atualizar','verificar') else None)
        if cmd=='atualizar':
            p.add_argument('--limite',type=int,default=None,help='Substituir o limite apenas nesta execução')
            p.add_argument('--rever',action='store_true',help='Antecipar nova verificação dos recursos')
    p=sub.add_parser('adicionar',help='Cadastrar uma pasta ou biblioteca HTTPS')
    p.add_argument('nome')
    p.add_argument('origem',help='Caminho de uma pasta local ou endereço HTTPS')
    p.add_argument('--tipo',choices=['pasta','texto','rss','sitemap','pagina'],
                   help='Pasta, documento único, feed, mapa XML ou página de links')
    p.add_argument('--idioma',default='pt')
    p.add_argument('--prefixo',default='/',help='Restringir links descobertos a este caminho no site')
    for name,description in [('descobrir','Sincronizar catálogo remoto'),('catalogo','Ver idiomas e estado das obras'),('importar','Enfileirar obras para o indexador')]:
        p=sub.add_parser(name,help=description)
        p.add_argument('id')
        if name=='importar':
            g=p.add_mutually_exclusive_group(required=True)
            g.add_argument('--todas',action='store_true',help='Incluir todas as obras atuais e futuras')
            g.add_argument('--obra',help='Identificador numérico ou código da obra')
            g.add_argument('--idioma',help='Selecionar obras que oferecem o idioma')
        if name=='catalogo':p.add_argument('--idioma')
    p=sub.add_parser('limite',help='Consultar ou definir o limite automático por hora')
    p.add_argument('id',help='Identificador da biblioteca')
    p.add_argument('valor',type=int,nargs='?',help='Tarefas por hora de 1 a 500 (720 para fc). Omita para consultar.')
    args=parser.parse_args()
    if args.cmd=='dicionarios':
        import lexicon
        print("Páginas offline / identificadas · novas tentativas pendentes")
        with closing(lexicon.connect()) as db:
            if not lexicon.attached(db):
                print("Fila em preparação")
                return
            errors=dict(db.execute("select src,count(*) from offline.job where saved is null and error is not null group by src"))
            for d in lexicon.sources():
                if d['queued']:
                    print(f"{d['offline']:6} / {d['queued']:6} · {errors.get(d['id'],0):4} · {d['name']}")
            print("Tomos da Wikisource lidos / encontrados", *db.execute(
                "select count(saved),count(*) from offline.job where kind='volume'").fetchone())
        return
    with closing(registry()) as c:
        if args.cmd=='automatico':
            from ritmo import worker
            return worker(c,exclusive,limite,run)
        if args.cmd=='limite':
            lib=c.execute('SELECT * FROM bibliotecas WHERE id=?',(args.id,)).fetchone()
            if not lib:raise ValueError('Biblioteca desconhecida')
            cap=limite(c,lib,args.valor)
            print(lib['nome'],'·',cap,'tarefas por hora')
            if lib['tipo']!='pasta':
                import ritmo
                ritmo.setup(c)
                print('Disponíveis na janela móvel de 60 minutos ·',ritmo.remaining(c,lib['id'],cap,now()))
            return 0
        if args.cmd in ('descobrir','catalogo','importar'):
            import colecoes
            if args.cmd=='catalogo':colecoes.command(c,args)
            else:
                with exclusive():colecoes.command(c,args)
            return 0
        if args.cmd in ('listar','estado'):
            items=c.execute('SELECT * FROM bibliotecas WHERE id=? OR ? IS NULL ORDER BY id',
                            (getattr(args,'id',None),)*2).fetchall()
            if not items:raise ValueError('Nenhuma biblioteca encontrada')
            for lib in items:show(c,lib,args.cmd=='estado')
            return 0
        # User changes go through the registry without waiting for a slow download.
        if args.cmd in ('pausar','retomar'):
            with c:
                updated=c.execute('UPDATE bibliotecas SET ativa=? WHERE id=?',
                                  (int(args.cmd=='retomar'),args.id)).rowcount
                if not updated:raise ValueError('Biblioteca desconhecida')
            print(args.id,'pausada' if args.cmd=='pausar' else 'ativada')
            return 0
        if args.cmd=='adicionar':
            kind=args.tipo or ('texto' if args.origem.startswith('https://') else 'pasta')
            site=register(c,args.nome,kind,args.origem,args.idioma,args.prefixo)
            with closing(shard(site)) as db:
                initialize(db,c.execute('SELECT * FROM bibliotecas WHERE id=?',(site,)).fetchone())
            print(f'{site} cadastrada. A próxima execução iniciará a coleta.')
            return 0
        with exclusive():
            with c:
                c.execute("UPDATE execucoes SET fim=?,detalhe='interrompida' WHERE fim IS NULL",(now(),))
                c.execute("UPDATE bibliotecas SET estado='interrompida' WHERE estado='em andamento'")
            if args.cmd=='iniciar':
                migrate(c,ROOT/'obras.sqlite3')
                for lib in c.execute('SELECT * FROM bibliotecas').fetchall():
                    with closing(shard(lib['id'])) as db,db:
                        initialize(db,lib)
                        summarize(db,lib['id'])
                return 0
            libs=c.execute('SELECT * FROM bibliotecas WHERE id=? OR ? IS NULL ORDER BY id',(args.id,args.id)).fetchall()
            if not libs:raise ValueError('Biblioteca desconhecida')
            problems=0
            for lib in libs:
                if args.cmd=='verificar':
                    with closing(shard(lib['id'])) as db,db:verify(db)
                    print(lib['id'],'íntegra')
                elif c.execute('SELECT ativa FROM bibliotecas WHERE id=?',(lib['id'],)).fetchone()[0]:
                    if args.limite is not None and not 1<=args.limite<=500:raise ValueError('Limite permitido de 1 a 500')
                    limit=args.limite or limite(c,lib)
                    problems+=run(c,lib,limit,args.rever)
                elif args.id:raise ValueError('Biblioteca pausada')
            return 3 if problems else 0

if __name__=='__main__':
    try:sys.exit(main())
    except sqlite3.IntegrityError as exc:sys.exit('Verifique duplicidade no cadastro ou a integridade do acervo. '+str(exc))
    except (ValueError,OSError,sqlite3.Error,httpx.HTTPError) as e:sys.exit(str(e))
