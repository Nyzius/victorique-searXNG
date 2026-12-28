from app.core import inquiry
from app.tools.catalog import classify

def test_choice():
    q="Victorique, qual dos filósofos da tua biblioteca consideras mais engenhoso e por quê?"
    opt=inquiry.Options(local_only=True)
    assert not inquiry.plan(q,classify(q),opt)
    assert inquiry.plan(q+" Cite fontes.",classify(q),opt)
    assert not inquiry.personal_choice(q,opt,True)
    assert not inquiry.personal_choice("A beleza é objetiva na sua opinião?",opt)

def test_direct():
    q="Localiza uma passagem em que Urráburu discorde explicitamente de Lossada. Caso não encontres, admite que não encontraste."
    a=dict(author="Juan José Urráburu",excerpt="Contra Lossadam")
    b=dict(a,excerpt="De anima")
    c=dict(a,author="Luis de Lossada")
    assert inquiry.direct_dispute(q,[a,b,c])==[a]
    assert inquiry.direct_dispute(q,[b,c])==[]
    assert inquiry.direct_dispute("Compara Lossada e Urráburu",[a,b,c]) is None
