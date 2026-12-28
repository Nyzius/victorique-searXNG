from app.core import passage_selection as ps,investigation as v,inquiry as i


def row(n,name,text):
    return dict(author=name,excerpt=text,url=str(n),profile="works")


def test_topic_before_authors():
    rows=[row(1,"Raimundo Lúlio","Bonitas et magnitudo."),
          row(2,"Anônimo","Essência e existência são conceitos."),
          row(3,"Luis de Lossada","A essência e a existência."),
          row(4,"Mário Ferreira dos Santos","A existência dos animais.")]
    assert [r["url"] for r in ps.ranked(rows,"essência e existência",True,4)]==["3","2"]
    assert [r["url"] for r in ps.ranked(rows,"essência e existência",False,4)]==["2","3"]


def test_spanish_and_latin():
    assert ps.confidence('essência e existência','existentia et essentia')[0]
    assert ps.confidence('matéria prima e ato entitativo','la materia incluye un acto entitativo relativo')[0]
    assert not ps.confidence('matéria prima e ato entitativo','el acto entitativo del espíritu')[0]
    assert not ps.confidence('imortalidade da alma','animal immortalis')[0]
    assert not ps.confidence('ato e potência','ato '+'x '*500+'potência')[0]
    assert not ps.ranked([row(1,'Francisco Suárez','Defesa da Fé')],'ato e potência',True,4)


def test_diversity_and_filters():
    rows=[row(n,'Francisco Suárez','acto y potencia') for n in range(5)]
    rows.append(row(6,'Luis de Lossada','ato e potência'))
    assert len(ps.ranked(rows,'ato e potência',True,12))==3
    assert not v.preferred_hits("ato e potência",i.Options(sites=['aquinas']),[])
    assert not v.preferred_hits("ato e potência",i.Options(),['São Tomás de Aquino'])


def test_generic_pruning():
    rows=[row(1,'A','Um longo estudo sobre ética argumentativa hoppeana.'),
          row(2,'B','Este artigo explica como se recupera de uma ressaca.')]
    ps.prune_unrelated([rows],'ética argumentativa hoppeana')
    assert len(rows)==1
