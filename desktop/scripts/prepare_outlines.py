"""Precompute local volume headings and numeric cross-references without an LLM."""
from pathlib import Path
from contextlib import closing
import sqlite3
from app.core.scholar import outline
from app.core.investigation import ROOT

def main():
    for path in sorted(ROOT.glob('acervo-pessoal-*.sqlite3')):
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            books=db.execute("""SELECT url,verificado,hash,versao FROM fila
                WHERE verificado>0 AND url IN (SELECT origem FROM secoes WHERE tipo='PDF')""").fetchall()
        n=0
        for origin,*revision in books:
            try:
                pages,_=outline(path,tuple(revision),origin)
                n+=len(pages)
            except sqlite3.OperationalError as exc:
                print(path.stem,exc,flush=True)
        print(path.stem,len(books),n,flush=True)

if __name__=='__main__':main()
