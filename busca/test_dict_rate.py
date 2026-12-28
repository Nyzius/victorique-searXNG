from test_dictionary_offline import worker
import dict_rate as pace
import time,pytest
from collections import Counter

def test_scheduler(worker):
    _,db=worker
    with db:
        for s in ['enc','lat','aulete']:
            db.execute("insert into job(src,url,kind) values(?,?,'entry')",(s,s))
    pick=lambda:pace.choose(db,'lirio',int(time.time()))['src']
    assert Counter(pick() for _ in range(100))==dict(mario=60,enc=25,lat=10,aulete=5)
    pace.prioritize(dict(rows=[dict(url='aulete',title='Ação')]),'acao')
    assert pick()=='aulete'
    with db:db.execute("update job set saved=1 where src in ('aulete','lat')")
    assert Counter(pick() for _ in range(17))==dict(mario=12,enc=5)

def test_limits(worker):
    _,db=worker
    def rate():return pace.panel()[0]['rate']
    assert rate()==720
    for _ in range(260):pace.adjust(db,'lirio',1,'')
    assert rate()==1200
    pace.adjust(db,'lirio',1,'HTTP 429')
    assert rate()==600
    with pytest.raises(ValueError):pace.panel(pace.Config(group='lirio',ceiling=1201,weights=[1]*4))
    pace.panel(pace.Config(group='lirio',ceiling=500,weights=[1]*4))
    assert rate()==500

def test_latency_and_extraction(worker):
    _,db=worker
    def rate():return pace.panel()[0]['rate']
    pace.adjust(db,'lirio',8,'')
    assert rate()==720
    pace.adjust(db,'lirio',1,'')
    for _ in range(5):pace.adjust(db,'lirio',1,'ValueError Texto ausente')
    assert rate()==720
    for _ in range(3):pace.adjust(db,'lirio',9,'')
    assert rate()==540
    with db:db.execute("update pace set rate=30 where g='lirio'")
    for _ in range(3):pace.adjust(db,'lirio',2,'')
    assert rate()==60
