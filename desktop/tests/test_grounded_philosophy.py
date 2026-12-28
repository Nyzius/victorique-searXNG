from app.core import inquiry as i
from app.tools.catalog import classify

def test_philosophy_relevance():
    q='a matéria prima possui algum ato entitativa?'
    assert 'works' in i.plan(q,classify(q),i.Options())
    k=i.policy.technical(q)
    assert k=="ato entitativo"
    assert i.policy.match_passage("La materia incluye un acto entitativo relativo.",k,q)
    assert not i.policy.match_passage("Prices of raw materials and economic action.",k,q)
    assert not i.policy.match_passage("acto entitativo del espíritu",k,q)

async def test_grounded_retry():
    rows=[dict(title="Disputaciones metafísicas",author="Francisco Suárez",profile="works",number=1,excerpt="La materia incluye un acto entitativo relativo.")]
    bad='Segundo São Agostinho, em sua obra "Tratado da Natureza Humana", sim. [1] Meu juízo: concordo.'
    assert i.policy.unsupported(bad,rows)
    good="Suárez fala de ato entitativo relativo [1]. Meu juízo: a distinção é pertinente."
    class Model:
        async def chat_stream(self,**kw):
            yield good
    assert await i.ground(Model(),"model","pergunta",bad,rows,4096,True)==good
    assert "Agostinho" not in await i.ground(None,"","pergunta",bad,rows,4096,True)
