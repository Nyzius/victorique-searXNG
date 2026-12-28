"""Só descartar a cópia de uma obra com correspondência no índice de Tomás."""
from index_works import norm

ALIASES={
    'o ente e a essencia':('On Being and Essence',),
    'sermao sobre o credo':("Sermons on the Apostles' Creed",),
    'sermoes sobre o pai nosso e a oracao angelical':("Sermons on the Lord's Prayer",'Sermons on the Hail Mary'),
    'suma de teologia':tuple('Suma Teológica · '+x for x in ('Pr','I','I-II','II-II','III','IIISup')),
}

def covered(db,author,title):
    if norm(author) not in {'santo tomas de aquino','sao tomas de aquino','tomas de aquino','thomas aquinas'}:
        return False
    needed=ALIASES.get(norm(title),(title,))
    available={norm(r[0]) for r in db.execute("SELECT livro FROM central.obras WHERE site='aq' AND secoes>0")}
    return all(norm(t) in available for t in needed)
