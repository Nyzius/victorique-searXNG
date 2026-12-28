import pytest
from index_works import doc
from catecismo import parse


def edition(markup, span='1-2'):
    return parse(f'https://www.vatican.va/archive/cathechism_po/index_new/sample_{span}_po.html',
                 doc(('<html><body>'+markup+'</body></html>').encode()))


def test_numbered_notes_never_replace_body():
    b=edition("""<p>PRIMEIRA PARTE</p><p>A PROFISSÃO DA FÉ</p>
        <p>ARTIGO 1</p><p>A REVELAÇÃO DE DEUS</p><p>I. O início</p>
        <p><b>1.</b> Primeiro parágrafo (2).</p><p>Continuação.</p>
        <p><b>2.</b> Segundo parágrafo (1).</p>
        <hr><p>Notas</p><p>1. Cf. <i>Jo</i> 8, 31.</p> 2. Texto <i>sem parágrafo</i>.
        <p>3. Nota sem chamada.</p>""")
    assert b[1]['body']=='1. Primeiro parágrafo (2).\n\nContinuação.'
    assert b[2]['body']=='2. Segundo parágrafo (1).'
    assert b[1]['path']==['PRIMEIRA PARTE · A PROFISSÃO DA FÉ','ARTIGO 1 · A REVELAÇÃO DE DEUS','I. O início']
    assert b[1]['notes']=={2:'Texto sem parágrafo.'}
    assert b[2]['notes']=={1:'Cf. Jo 8, 31.'}
    assert b[2]['other']=={3:'Nota sem chamada.'}


def test_numbering_restarts_in_official_page():
    b=edition('<p>89. Existe uma ligação (1).</p><hr><p>1. Cf. Jo 8.</p><p>89. Cf. Rm 12.</p>','89-89')
    assert b[89]['body'].startswith('89. Existe')
    assert b[89]['notes']=={1:'Cf. Jo 8.'}
    assert b[89]['other']=={89:'Cf. Rm 12.'}


def test_incomplete_pages_fail_before_replacement():
    with pytest.raises(ValueError):
        edition('<p>1. Texto.</p><hr><p>2. Só nota.</p>')
    with pytest.raises(ValueError):
        edition('<p>1. Texto.</p><p>2. Texto.</p><p>1. Nota.</p>')


def test_credos_are_not_endnotes():
    b=edition("""<p>184. A fé.</p><hr><p>CREDO</p>
        <table><tr><td>Apóstolos (1)</td><td>Niceia (2)</td></tr>
        <tr><td>Creio</td><td>Creio em um só Deus</td></tr></table>
        <hr><p>1. Primeira.</p><p>2. Segunda.</p>""",'184-184')[184]
    assert b['table']['rows'][1]==['Creio','Creio em um só Deus']
    assert b['body']=='184. A fé.'
    assert b['notes']=={1:'Primeira.',2:'Segunda.'}
