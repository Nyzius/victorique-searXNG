import asyncio
from contextlib import closing
import sqlite3
import pytest
import bibliography as bib
import research as r
import numpy as np

def test_rrf():
    a,b,c=[dict(section=x) for x in 'abc']
    assert r.rrf([a,b],[c,b])[0]==b
    assert r.rrf([a,b],[])==[a,b]

def test_all_filters():
    rows,_=r.collect('avareza','pt-BR','','','','pt',r.Filters(sites=['aq'],phrase='avareza',exclude='avareza'),None)
    assert not rows
    rows,_=r.collect('avareza','pt-BR','','','','pt',r.Filters(sites=['aq'],title='avareza'),None)
    assert rows and all(x['source']=='Aquinas.cc' and 'avareza' in x['title'].lower() for x in rows)
    rows,_=r.collect('*','pt-BR','','','','',r.Filters(family='ludwig von mises / acao humana'),None)
    assert {x['language'] for x in rows}=={'pt','en'}

def test_card_alias():
    assert bib.canonical("Santo Tomás de Aquino")==bib.canonical("São Tomás de Aquino")
    assert bib.family('Mises, Ludwig von','Human Action')==bib.family('Ludwig von Mises','Ação Humana')
    assert bib.classify('Sumário','')=='sumario'
    assert bib.classify('Notas de rodapé','')=='notas'
    assert bib.extract_fields('ISBN 978-85-00000-00-1\nEditora: Teste\nAno: 2021')['ano']=='2021'

def test_cache_and_vector(monkeypatch,tmp_path):
    calls=[]
    async def fake(xs):
        calls.append(xs)
        return [[.1]*768]
    monkeypatch.setattr(r.semantic,'embed',fake)
    async def both():
        r.cache.clear()
        await r.embedding('uma consulta')
        await r.embedding('uma consulta')
    asyncio.run(both())
    assert len(calls)==1
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript("""ATTACH ':memory:' AS emb; CREATE TABLE emb.vectors(id,section,vec);
          CREATE TABLE sections(id,lang); INSERT INTO sections VALUES('a','pt'),('b','en');
          CREATE TABLE fragmentos(id,secao); INSERT INTO fragmentos VALUES(1,'a'),(2,'b');""")
        db.executemany('INSERT INTO emb.vectors VALUES(?,?,?)',[(1,'a',bytes([2])*768),(2,'b',bytes([2])*768)])
        assert [i for _,i in r.ranked_vectors(db,np.ones(768),'s.lang=?',['pt'])]==[1]

def test_aquinas_priority():
    for title in ['O Ente e a Essência','De ente et essentia','De ente a essência']:
        rows,_=r.collect(title,'pt-BR','','','','',r.Filters(),None)
        assert [x['ref'] for x in rows]==['DeEnte','DeEnte.Pr']+['DeEnte.C'+str(n) for n in range(1,7)]
        assert r.works.catalogue(title)[0]['source']=='Aquinas.cc'
    rows,_=r.collect('O ente e a essência','pt-BR','portal','','','',r.Filters(),None)
    assert not any(r['book']=='O Ente e a Essência' for r in rows)
    assert r.works.catalogue('O Ente e a Essência','portal')[0]['source']=='Portal Conservador'
    assert r.works.search('Santo Tomás de Aquino','pt-BR')[0]['source']=='Aquinas.cc'
    rows=[dict(book='Livro',kind=k) for k in ('PDF','EPUB','HTML')]
    assert r.works.prefer_editions(rows)[0]['kind']=='HTML'
