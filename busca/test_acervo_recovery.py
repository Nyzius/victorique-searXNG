import pytest,zipfile
import biblia,index_works

def test_partial_numbers():
    page=index_works.doc(b"<title>Biblia Ave Maria</title><h1>Jonas 1</h1><p>1. A</p><p>3. B</p><p>30. C</p>")
    gaps=[]
    assert biblia.parse(page,'Jonas',1,gaps=gaps)=="1. A\n\n3. B\n\n30. C"
    assert gaps==['2','4–29']
    with pytest.raises(ValueError):biblia.parse(page,'Jonas',1)

def test_epub_accents(tmp_path):
    path=tmp_path/'test.epub'
    with zipfile.ZipFile(path,'w') as z:
        z.writestr('META-INF/container.xml','<container><rootfile full-path="book.opf"/></container>')
        z.writestr('book.opf','<package><manifest><item id="a" href="Ale%CC%81m.xhtml"/></manifest><spine><itemref idref="a"/></spine></package>')
        z.writestr('Além.xhtml','<html><body><h1>Teste</h1><p>'+('Exemplo '*300)+'</p></body></html>')
    assert list(index_works.epub(path))
