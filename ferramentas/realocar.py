"""Conecta somente as pastas novas. As edições da distribuição continuam congeladas."""
import sqlite3
from pathlib import Path
from contextlib import closing

def realocar(base):
    pasta=base/'busca/bibliotecas'
    if not (pasta/'catalogo.sqlite3').is_file():
        raise SystemExit("Catálogo ausente")
    with closing(sqlite3.connect(pasta/'catalogo.sqlite3')) as cat, cat:
        for site,origem,idioma in cat.execute("SELECT id,origem,idioma FROM bibliotecas WHERE tipo='pasta'").fetchall():
            if site!='acervo-pessoal-'+idioma or not idioma.isalpha():
                raise ValueError('Biblioteca local desconhecida')
            novo=base/'desktop/Acervo pessoal'/idioma
            if str(novo)==origem: continue
            if origem!='/VICTORIQUE/ACERVO/'+idioma:
                raise ValueError('Catálogo já personalizado. Não sobrescrever.')
            arquivo=pasta/(site+'.sqlite3')
            with closing(sqlite3.connect(arquivo.as_uri()+'?mode=ro',uri=True)) as db:
                if db.execute("SELECT 1 FROM fila WHERE papel='local' OR url LIKE 'file:%'").fetchone():
                    raise ValueError('Fila com originais locais em '+site)
            novo.mkdir(exist_ok=True,parents=True)
            cat.execute('UPDATE bibliotecas SET origem=? WHERE id=?',(str(novo),site))
    print('Pastas conectadas. Edições importadas preservadas.')

if __name__=='__main__':
    realocar(Path(__file__).resolve().parents[1])
