from contextlib import closing
import pytest
import server,works,biblia,live_works
from fastapi.testclient import TestClient
from index_works import doc

def test_links():
    assert len(biblia.BOOKS)==73
    assert sum(n for slug,n in biblia.BOOKS.values())==1334
    for q,expected in [('Jo 3,16',('São João',3,16)),('Jó 2',('Jó',2,None)),('1 Cor 13:4',('I Coríntios',13,4)),('Gn 1',('Gênesis',1,None)),('Ap 22',('Apocalipse',22,None))]:
        assert biblia.reference(q)==expected
    assert biblia.reference('12,4','São João')==('São João',12,4)
    assert biblia.reference('CIC 2536') is None
    with pytest.raises(ValueError):biblia.url('Gênesis',51)
    assert works.search('Jo 22','pt-BR')==[]
    assert works.search('Jo 3,16','pt-BR')[0]['url']==biblia.ROOT+'sao-joao/3/'
    assert works.catalogue('Bíblia Ave Maria','biblia')

def test_edition():
    html='<title>Gênesis, 1 - Bíblia Ave Maria</title><h1>Gênesis, 1</h1><p><b>1.</b> Primeiro.</p><p>2. Segundo.</p><h2>Notas</h2><p>3. Comentário</p>'
    tree=doc(html.encode())
    assert biblia.parse(tree,'Gênesis',1)=='1. Primeiro.\n\n2. Segundo.'
    with pytest.raises(ValueError):biblia.parse(tree,'Gênesis',2)
    with pytest.raises(ValueError):biblia.parse(doc(html.replace('Ave Maria','Outra').encode()),'Gênesis',1)
    with pytest.raises(ValueError):biblia.parse(doc(html.replace('2. Segundo','5. Segundo').encode()),'Gênesis',1)

def test_edition_api():
    with TestClient(server.app,base_url=server.BASE,headers={'Origin':server.BASE}) as client:
        opts=[o for o in client.get('/obras').json() if o['site']=='biblia']
        assert len(opts)==73
        catalog=client.post('/buscar',json={'q':'Bíblia Ave Maria','profile':'books','source':'biblia','page':5}).json()
        assert catalog['candidates']==73 and catalog['rows'][-1]['title']=='Apocalipse'
        for page,chapter in [(1,1),(2,19),(3,37)]:
            data=client.post('/buscar',json={'q':'*','profile':'works','book':'Gênesis','source':'biblia','page':page}).json()
            assert data['candidates']==50 and data['rows'][0]['url']==biblia.url('Gênesis',chapter)
