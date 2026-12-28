from app.core import inquiry as lib, intellectual_profile as profile
from app.tools.catalog import classify

def test_catalog():
    rows=[dict(author="Raimundo Lúlio",book="Arte Breve",n=31)]
    assert profile.digest(rows,"Quem mais admiras?")=={"Raimundo Lúlio":["Arte Breve"]}
    assert not profile.digest(rows,"Por que admiras Molina?")

def test_doctrine():
    for q in ("Concordas com Molina?", "O que é a ciência média?"):
        assert lib.plan(q,classify(q),lib.Options(local_only=True))==["works"]
    assert not lib.plan("Molina, sem pesquisar",classify("Molina"),lib.Options())

def test_quotes():
    rows=[dict(profile="works",number=1,excerpt="uma frase\nda edição"),dict(profile="works",number=2,excerpt="outra página")]
    assert profile.quotation("O que ele sustenta?",rows)
    assert not profile.quotation("sem citações",rows)
    assert not lib.check('“uma frase da edição” [1]',rows)
    assert lib.check('“uma frase da edição” [2]',rows)
    assert lib.check('“uma frase adulterada” [1]',rows)

def test_molinist_conditional_question():
    q="Concordas com a solução molinista para o problema dos futuros condicionados livres?"
    assert lib.plan(q,classify(q),lib.Options(local_only=True))==["works"]
    assert lib.extract_authors([{"author":"Luis de Molina"}],q)==["Luis de Molina"]
    terms=lib.investigation.terms(q,"natural")
    assert "ciência média" in terms and "futuros condicionados" in terms
    row=dict(title="Concordia · Harmonia · Página 481",excerpt="Antes. 11. Na seção anterior futuros condicionados e ciência média. A menção ao arrependimento é uma nota.")
    assert lib.isolated_paragraph(row)=="11. Na seção anterior futuros condicionados e ciência média."

def test_model_reference_format():
    rows=[dict(number=1,excerpt="texto")]
    assert lib.fix_references("Tese [n=1].",rows)=="Tese [1]."
    assert lib.check(lib.fix_references("Tese [n=2].",rows),rows)
