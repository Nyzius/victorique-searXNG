import sqlite3
import tempfile
from pathlib import Path
import httpx,pytest
from contextlib import closing
import main,store,sync,sources

@pytest.fixture
def central(tmp_path,monkeypatch):
    base=tmp_path/'dados'
    for module in (main,store,sync):monkeypatch.setattr(module,'HOME',base)
    with closing(store.registry()) as c:yield c

def lib(c,root,kind='pasta',prefix='/'):
    code=main.register(c,'Coleção Teste',kind,str(root),'pt',prefix)
    return c.execute("SELECT * FROM bibliotecas WHERE id=?",(code,)).fetchone()

def test_local_rollback(central,tmp_path):
    folder=tmp_path/'Livros'
    folder.mkdir()
    a=folder/'Autor - Título.txt'
    a.write_text('avareza e cobiça')
    other=folder/'Outro.md'
    other.write_text('liberdade')
    b=lib(central,folder)
    assert sync.run(central,b,1)==0
    assert sync.run(central,b,1)==0
    assert sync.run(central,b,1)==0
    with closing(store.shard(b['id'])) as db:
        def results(q):
            return db.execute('SELECT count(*) FROM busca WHERE busca MATCH ?',(q,)).fetchone()[0]
        assert results('avareza')==1
        assert results('liberdade')==1
        assert db.execute('select count(*) from secoes').fetchone()[0]==2
        a.write_text('propriedade privada')
        assert sync.run(central,b,10)==0
        assert results('avareza')==0 and results('propriedade')==1
        a.write_text('')
        assert sync.run(central,b,10)==1
        assert results('propriedade')==1
        a.write_text('escolástica')
        assert sync.run(central,b,10,True)==0
        assert results('escolastica')==1
        assert results('propriedade')==0
        store.verify(db)

@pytest.mark.parametrize('kind,src',[
    ('rss','<rss><item><title>Livro</title><link>https://example.org/biblioteca/a</link></item></rss>'),
    ('sitemap','<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.org/biblioteca/a</loc></url></urlset>'),
    ('pagina','<html><a href="/biblioteca/a">livro</a><a href="/skip">outro</a><a href="https://example.net/biblioteca/b">externo</a></html>')])
def test_remote(central,monkeypatch,kind,src):
    b=lib(central,'https://example.org/indice',kind,'/biblioteca/')
    monkeypatch.setattr(sources.time,'sleep',lambda x:None)
    captured=[]
    def respond(r):
        captured.append(r.url.path)
        if r.url.path=='/robots.txt':return httpx.Response(404)
        if r.headers.get('if-none-match')=='"original"':return httpx.Response(304)
        if r.url.path=='/indice':return httpx.Response(200,text=src,headers={'ETag':'"original"'})
        assert r.url.path=='/biblioteca/a'
        return httpx.Response(200,text='<html><h1>Livro</h1><article><p>Discussão detalhada sobre a origem da propriedade e da liberdade.</p></article></html>')
    monkeypatch.setattr(sync,'Network',lambda origin:sources.Network(origin,httpx.MockTransport(respond)))
    assert sync.run(central,b,5)==0
    assert captured==['/robots.txt','/indice','/biblioteca/a']
    assert sync.run(central,b,5,True)==0
    assert central.execute('select count(*) from obras').fetchone()[0]==1
    assert central.execute('select inalterados from execucoes order by id desc').fetchone()[0]==2

def test_limits(central):
    for url in ('http://example.org','https://localhost','https://127.0.0.1','https://a:b@example.org/','https://example.org:123'):
        with pytest.raises(ValueError):sources.safe_url(url)
    with main.exclusive(),pytest.raises(ValueError):
        with main.exclusive():pass
    lib(central,'https://example.org','texto')
    with pytest.raises((ValueError,sqlite3.IntegrityError)):lib(central,'https://example.org','texto')

def test_formats():
    assert list(sources.parse_pdf(sync.STORE/'anatomia.pdf'))
    assert list(sources.epub(sync.STORE/'etica.epub'))

def test_aquinas(central):
    b=lib(central,'https://aquinas.cc/','texto')
    with closing(store.shard(b['id'])) as db,db:
        import json
        url='https://aquinas.cc/la/pt/~ST.II-II'
        store.enqueue(db,url,'volume','Suma','Tomás','pt',182)
        row=db.execute('SELECT * FROM fila').fetchone()
        read=lambda p:json.loads((sync.STORE/p).read_bytes())[1]
        sync.update_volume(db,row,{'structure':read('str182'),'rows':read('pt182')})
        assert db.execute("select count(*) from secoes where referencia='ST.II-II.Q118.A7'").fetchone()[0]==1

def test_alternative(central,monkeypatch):
    b=lib(central,'https://example.org/indice','pagina')
    with closing(store.shard(b['id'])) as db,db:
        store.enqueue(db,'https://example.org/livro','ficha','Livro','Autor','pt')
        row=db.execute("SELECT * FROM fila").fetchone()
        sources.discover(db,b,row,b'<a href="/a.pdf">pdf</a><a href="/b.epub">epub</a>')
        db.execute("update fila set proxima=9999999999 where papel='ficha'")
        db.execute("insert into meta values('fila',1)")
    class Fake:
        def __init__(self,root):pass
        def close(self):pass
        def get(self,url,row):
            if url.endswith('epub'):raise ValueError('HTTP 404')
            assert url.endswith('.pdf')
            return (sync.STORE/'anatomia.pdf').read_bytes(),{}
    monkeypatch.setattr(sync,'Network',Fake)
    assert sync.run(central,b,2)==0
    assert central.execute("select sum(secoes) from obras").fetchone()[0]>0

def test_interrupted(central,tmp_path):
    folder=tmp_path/'pasta'
    folder.mkdir()
    (folder/'Obra.txt').write_text('O direito natural e suas fontes.')
    b=lib(central,folder)
    sync.run(central,b,1)
    with closing(store.shard(b['id'])) as db:
        with pytest.raises(KeyboardInterrupt),db:
            db.execute('DELETE FROM secoes')
            raise KeyboardInterrupt()
        assert db.execute("SELECT count(*) FROM busca WHERE busca MATCH 'natural'").fetchone()[0]==1
        store.verify(db)

def test_cli(tmp_path,monkeypatch,central):
    folder=tmp_path/'Coleção'
    folder.mkdir()
    (folder/'Autor - Título.txt').write_text('Substância e acidente')
    def call(*args):
        monkeypatch.setattr(main.sys,'argv',['acervo',*args])
        return main.main()
    assert call('adicionar','Livros de teste',str(folder))==0
    with main.exclusive():assert call('pausar','livros-de-teste')==0
    assert call('atualizar')==0
    assert central.execute('select count(*) from obras').fetchone()[0]==0
    assert call('retomar','livros-de-teste')==0
    assert call('atualizar','livros-de-teste')==0
    assert call('estado','livros-de-teste')==0
    assert call('verificar')==0
    assert central.execute('select titulo from catalogo').fetchone()[0]=='Título'

def test_catalog_incremental(central):
    import colecoes as co,json
    central.execute("INSERT INTO bibliotecas(id,nome,tipo,origem) VALUES('aq','Aquino','integrada',?)",(co.BASE,))
    central.commit()
    editions=[[1,'English',1,'en','text'],[2,'Português',1,'pt','text']]
    items=[[97,'Título',editions,2,1,'DeEnte']]
    calls=[]
    class Net:
        def get(self,url,payload=None):
            calls.append(url)
            if url.endswith('/init'):data={'navTreeRoot':[['Grupo',items,0]]}
            elif url.endswith('getStructure'):
                tree={'c':[{'r':'DeEnte.C1','t':'Capítulo','i':0,'c':[{'r':'DeEnte.C1.A1','t':'Artigo','i':1}]}]}
                data=[9,['xx',json.dumps(tree)]]
            else:
                data=[9,[None,None] if payload['did']=='2' else [[1,'Hello'],[2,'World']]]
            return json.dumps(data).encode(),{}
    net=Net()
    with closing(store.shard('aq')) as db:
        co.refresh(db,'aq',net)
        with db:
            assert co.schedule(db,language='pt')==1
            assert co.schedule(db,work='97')==0
            db.execute("INSERT INTO meta VALUES('todas','1')")
        row=db.execute('SELECT * FROM fila').fetchone()
        assert row['idioma']=='pt'
        assert sync.process(db,{'id':'aq'},row,net)
        result=db.execute('SELECT * FROM secoes ORDER BY ordem DESC').fetchone()
        assert result['url'].endswith('/la/en/~DeEnte.C1.A1')
        assert result['titulo']=='Capítulo · Artigo'
        row=db.execute('SELECT * FROM fila').fetchone()
        assert not sync.process(db,{'id':'aq'},row,net)
        assert calls[-1].endswith('getStructure')
        items.append([99,'Outro',editions,2,1,'Outro'])
        co.refresh(db,'aq',net,True)
        assert db.execute('SELECT count(*) FROM fila').fetchone()[0]==2

def test_limite_por_biblioteca(central,tmp_path,monkeypatch,capsys):
    import sys
    b=lib(central,'https://example.org/','pagina')
    assert main.limite(central,b)==12
    def cli(*args):
        monkeypatch.setattr(sys,'argv',['acervo',*args])
        return main.main()
    assert cli('limite',b['id'],'60')==0
    with pytest.raises(ValueError):cli('limite',b['id'],'501')
    seen=[]
    monkeypatch.setattr(main,'run',lambda c,l,n,f:seen.append(n) or 0)
    cli('atualizar')
    cli('atualizar',b['id'],'--limite','2')
    cli('atualizar',b['id'])
    assert seen==[60,2,60]

def test_rolling_window(central,monkeypatch):
    import ritmo
    ritmo.setup(central)
    t=10000
    monkeypatch.setattr(ritmo,'now',lambda:t)
    ritmo.charge(central,'na')
    t+=30
    ritmo.charge(central,'na')
    assert ritmo.remaining(central,'na',2,t)==0
    assert ritmo.remaining(central,'na',2,t+3570)==1
    assert ritmo.remaining(central,'irb',2,t)==2
    ritmo.feedback(central,'na',30,4,'HTTP 429',1800)
    assert central.execute('select pausa from ritmo').fetchone()[0]==t+1800
    original=central.execute('select espera from ritmo').fetchone()[0]
    t+=1801
    ritmo.feedback(central,'na',30,4,'')
    assert central.execute('select espera from ritmo').fetchone()[0]<original


def test_irb_html(central):
    import fontes
    with closing(store.shard('irb')) as db,db:
        lib={'id':'irb','origem':'https://rothbardbrasil.com/','prefixo':'/','idioma':'pt'}
        store.enqueue(db,lib['origem']+'livro/','ficha','Teste','Autor','pt')
        row=db.execute('SELECT * FROM fila').fetchone()
        sources.discover(db,lib,row,b'<div class="td-post-content"><p><a href="/um/">Um</a><a href="/dois/">Dois</a><a href="https://example.org/">Outro</a></p></div>')
        assert db.execute("select count(*) from fila where papel='irbhtml'").fetchone()[0]==2
        part=db.execute("select * from fila where papel='irbhtml' order by ordem").fetchone()
        fontes.handle(db,lib,part,b'<h1>Um</h1><div class="td-post-content"><p>'+b'obra '*100+b'</p></div>')
        assert db.execute('select ordem from secoes').fetchone()[0]==1

def test_section_delta(central,tmp_path):
    folder=tmp_path/'Livros'
    folder.mkdir()
    site=lib(central,folder)['id']
    url='https://example.org/doc'
    with closing(store.shard(site)) as db:
        with db:store.enqueue(db,url,'texto')
        def apply(body):
            with db:
                store.prepare(db,{'url':url})
                for n,text in enumerate(('Parte fixa',body)):
                    store.section(db,site,url,'Livro','Autor','pt','HTML',n,str(n),text,url)
                store.finish(db)
            return [tuple(r) for r in db.execute('SELECT p.id,p.secao,p.texto FROM trechos p JOIN secoes s ON s.id=p.secao ORDER BY s.ordem')]
        first=apply('Rascunho')
        second=apply('Definitivo')
        assert first[0]==second[0]
        assert first[1][1]==second[1][1] and first[1][0]!=second[1][0]
        assert not db.execute("SELECT 1 FROM busca WHERE busca MATCH 'rascunho'").fetchone()
        assert db.execute("SELECT 1 FROM busca WHERE busca MATCH 'definitivo'").fetchone()
        assert 'texto' not in [x[1] for x in db.execute("PRAGMA table_info(fragmentos)")]

def test_pdf_queue(central,tmp_path,monkeypatch):
    import pdf_jobs
    folder=tmp_path/'Livros'
    folder.mkdir()
    library=lib(central,folder)
    url='https://example.org/obra.pdf'
    with closing(store.shard(library['id'])) as db:
        with db:store.enqueue(db,url,'texto','Título','Autor','pt')
        row=db.execute('SELECT * FROM fila WHERE url=?',(url,)).fetchone()
        pdf_jobs.stage(library['id'],row,b'%PDF-test',{})
        path=pdf_jobs.job(library['id'])
        monkeypatch.setattr(sources,'extract',lambda *a,**kw: ('Título','PDF',[(1,'Página 1','Texto por OCR')]))
        pdf_jobs.publish(library,path)
        assert not path.exists()
        assert db.execute("SELECT texto FROM secoes").fetchone()[0]=='Texto por OCR'
