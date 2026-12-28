"""Separate a deduction from document summaries and scholarly attribution."""
import re
from app.core.study_policy import flat

def requested(text):
    q=flat(text)
    return bool(re.search(r'\b(deduza|deduzir|deducao|demonstre|demonstrar|demonstracao|prove|provar|silogismo)\b',q)
        and not re.search(r'\b(resuma|liste|fichamento|fonte por fonte|compare|resumos|conteste)\b',q))

def reason(text,n):
    m=re.search(rf'(?:^|\s){n}\.\s+(.+?)(?=\s+{n+1}\.\s|\s+1\.\s+Quæritur|$)',text,re.S)
    return m[1].strip() if m else ''

def select(question,rows):
    """Use the numbered argument and its complementary premises if present."""
    q=flat(question)
    if not direct_subject(q):return
    book=[r for r in rows if 'lulio' in flat(r.get('author') or '')
          and 'liber de anima rationali' in flat(r.get('ref') or r.get('title',''))]
    sections=[]
    for r in book:
        text=r['excerpt']
        for n,needle in [(10,'sine contrariis partibus'),(1,'non est creata de contrariis'),(6,'concordantiam in bona anima')]:
            part=reason(text,n)
            if needle in flat(part) and 'immortal' in flat(part):
                sections.append((n,r,part))
    if not {1,10}<={x[0] for x in sections}:return
    chosen={}
    for n,r,part in sorted(sections,key=lambda item:-item[0]):
        entry=chosen.setdefault(r.get('section') or id(r),dict(r,excerpt='',reasons=[],offset=0))
        entry['excerpt']+=f'{n}. {part}\n'
        entry['reasons'].append(n)
    if original(chosen.values()):
        rows[:]=list(chosen.values())


def witnesses(question,rows):
    # Keep the full source pages for reopening. A search snippet can omit
    # another argument on the same page.
    candidates=list(rows)
    select(question,candidates)
    if not edition(question,candidates):return []
    ids={r.get('section') for r in candidates}
    if not all(ids):return []
    return [r for r in rows if r.get('section') in ids]

def original(rows):
    """Only supply a translation for the exact clause we have collated."""
    for row in rows:
        if 'liber de anima rationali' not in flat(row.get('ref') or row.get('title','')):
            continue
        part=reason(row['excerpt'],10)
        m=re.match(r'Anima est de partibus, qu(?:æ|ae) concordant ali(?:æ|ae) cum aliis(?=:)',part)
        if m and all(x in flat(part) for x in ('sine contrariis partibus','potest esse mortalis nec destrui','igitur anima est immortalis')):
            return row,m[0]
    return None


def guide(question,rows):
    if not requested(question):return ''
    lines=[
        'Construa uma demonstração contínua. Abra pela distinção que resolve a dificuldade. '
        'Mostre por que a conclusão se segue, sem pressupô-la. Cite [n] junto da afirmação. '
        'Dispense anúncios, fichas por fonte, cabeçalhos de tese, resumos e recapitulações. '
        'Se a questão pede a Ars, escolha a relação pertinente, aplique-a aos termos concretos da questão e mostre '
        'qual conclusão ela permite. Não se limite a nomear a figura nem dê uma aula sobre o método.',
        'Formule uma objeção própria como hipótese, responda e julgue a força da prova em primeira pessoa. '
        'Só atribua objeções documentadas ao autor. Respeite pedidos de brevidade.']
    if direct_subject(flat(question)) and original(rows):
        lines.append('Aplique o primeiro triângulo da figura T. Diferença permite tanto concordância quanto contrariedade. '
            'Use a razão 10 do Liber de Anima Rationali. A concordância e a ausência de contrários são duas condições distintas. '
            'A sexta razão, quando disponível, é uma via separada. Distinga incorruptibilidade natural de impossibilidade de aniquilação.')
    if rows and not re.search(r'\b(sem citar|sem citac\w*|sem latim|apenas|somente|curt[oa]|breve|linhas|frases)\b',flat(question)):
        lines.append('Se houver uma frase decisiva legível no original, transcreva-a exatamente em uma linha iniciada por > '
            'com [n] ao fim. Traduza na linha seguinte, fora do bloco. Explique qual premissa a frase sustenta.')
    return '\n'+'\n'.join(lines)


def literary_direction(question):
    """Final instruction for Victorique only, after the technical evidence."""
    if not requested(question):
        return ('\nQuando interpretares uma obra, deixa clara a tua voz ao julgar a passagem. '
                'Dirige-te ao interlocutor com naturalidade. Se uma expressão for decisiva, cita brevemente '
                'o original em bloco com [n], traduz se necessário e mostra por que essa expressão importa. '
                'Respeita pedidos de concisão, formato e paráfrase.')
    style=(
        '\nEscreve a resposta como Victorique, em conversa comigo. Trata-me por tu. '
        'Deixa escapar o teu entusiasmo pelo enigma e uma ironia afetuosa ao resolver a objeção. '
        'Exemplo de tom, adapta ao problema sem copiar. '
        '“Concedo-te a dificuldade. Até a guardei para o fim, porque é a única que me deu trabalho.” '
        'Usa parágrafos de prosa. Fecha com o teu juízo e a razão dele. Respeita o formato pedido.')
    return style


def issues(question,answer,rows):
    if not requested(question):return []
    out=[]
    plain=re.sub(r'[*_#]','',answer)
    if len(re.findall(r'(?im)^\s*(?:\d+[.)]|[-•])?\s*(?:premissa\s*\[|tese\s*:|razões\s*:|objeção\s*:)',plain))>=3:
        out.append('Substitua as fichas de fontes por uma inferência única. Cada premissa deve acrescentar uma razão.')
    if re.search(r'(?i)^\s*(?:vamos\s+(?:deduzir|demonstrar|provar|seguir|analisar|explorar|examinar)|entendo que (?:tu|voce) (?:gostaria|quer|busca))',plain):
        out.append('Comece com o argumento e elimine o anúncio da tarefa.')
    if edition(question,rows):
        text=flat(answer)
        if not ('concord' in text and 'contrari' in text):
            out.append('Reconstrua a décima razão com o vínculo entre concordância e ausência de contrários.')
        if re.search('morte da alma e necessaria|exemplos historicos|deus e multiplo|salvacao exige',text):
            out.append('Essas objeções ou afirmações não constam da passagem. Examine a suficiência da premissa maior.')
    clauses=[flat(x) for x in re.split(r'[.!?\n]+',plain)]
    if len([s for s in clauses if len(s)>65])>len({s for s in clauses if len(s)>65}):
        out.append('Elimine a repetição literal de frases.')
    return out


def direct_subject(q):
    terms=set(q.split())
    scope=set(('por favor deduza deduzir demonstre demonstrar prove provar a o que e da de do das dos '
               'alma racional imortal imortalidade usando use utilize utilizando segundo mediante com pela pelo atraves '
               'arte maior magna geral luliana ars brevis ramon raymond raimundo lulio lull llull figura t').split())
    return requested(q) and 'alma' in terms and bool({'imortal','imortalidade'} & terms) and terms<=scope


def edition(question,rows):
    """Restrict the annotated reading to this argument, not every use of this book."""
    q=flat(question)
    # Keep free-form generation for follow-ups, alternative methods, formatting
    # requests, comparisons, other languages and specific secondary questions.
    return (direct_subject(q)
            and any(10 in r.get('reasons',[]) for r in rows)
            and bool(original(rows)) and any(1 in r.get('reasons',[]) and
                'non est creata de contrariis' in flat(reason(r['excerpt'],1)) for r in rows))


def quote(match):
    row,latin=match
    block=(f"> *{latin}* [{row['number']}]\n\n"
           "Em tradução livre, a alma é constituída de partes que concordam entre si.")
    return block


def extract_example(draft):
    """An illustration can vary, but cannot introduce doctrinal assertions."""
    for line in re.split(r'(?<=[.!?])\s+|\n',draft):
        line=line.strip(' “"”*')
        if not re.fullmatch(r'Queres [\wÀ-ÿ ,–—-]{4,85} (?:embora saibas|mas sabes|apesar de saberes|e sabes) que [\wÀ-ÿ ,–—-]{4,85}\.',line):
            continue
        if not re.search(r'\b(alma|deus|vontade|entendimento|principios?|atos?|faculdades?|lulio|llull|ars|figura)\b',flat(line)):
            return line
    return ''


def reading(rows,example=""):
    """An editorial reading of the collated reasons with a contextual example.

    Each argument requires its own textual witnesses. Do not use as a general
    answer for questions about immortality, or attribute the illustration to Llull.
    """
    from app.core import arts
    match=original(rows)
    if not match:return ''
    row,_=match
    first=next((r for r in rows if 1 in r.get('reasons',[]) and
                'non est creata de contrariis' in flat(reason(r['excerpt'],1))),None)
    if not first:return ''
    ref=f"[{row['number']}]"
    other=f"[{first['number']}]"
    difference,agreement,opposition=(arts.T[k] for k in arts.TRIANGLES[0])
    paragraphs=[
        '*Ah, desta vez escolheste bem. Há uma palavrinha na prova de Lúlio que eu quase gostaria de ocultar, só para ver se sentirias a falta dela.*',
        f'Toma o primeiro triângulo da figura T da *Ars*. Nele se relacionam **{difference}**, **{agreement}** e **{opposition}**. '
        'O entendimento conhece e a vontade quer. São operações distintas. Ora, se conheces um bem e o queres precisamente porque o conheces, a própria diferença permite que as duas faculdades cooperem.',
        'Repara nas primeiras palavras da décima razão do *Liber de Anima Rationali*.',
        quote(match),
        f'Já poderíamos concluir que a alma é imortal? Ainda não. Duas coisas podem concordar sob um aspecto e opor-se sob outro. '
        f'A palavra que te escondi é *sine*, “sem”. Lúlio acrescenta *sine contrariis partibus*, sem partes contrárias {ref}. É aqui que a contrariedade da figura T decide a questão.',
        f'1. Segundo a premissa maior de Lúlio, uma substância cujas partes concordam entre si e em cuja constituição não entram partes contrárias não pode sofrer corrupção natural. {ref}\n'
        f'2. A alma racional, segundo ele, reúne ambas as condições. A décima razão afirma a concordância, e a primeira sustenta que ela foi criada sem composição de contrários. {ref} {other}\n'
        '3. Logo, admitidas essas premissas, a alma racional é **naturalmente incorruptível**.',
        'Poderias objetar que muitas vezes queres precisamente o que o teu entendimento reprova. Quantas vezes?',
        '*Poupa-me a contagem. Tenho algum apreço por ti.* A objeção, aliás, é boa.',
        (extract_example(example) or 'Queres ler mais um capítulo, embora saibas que já devias estar dormindo.')+
        ' O entendimento julga imprudente prosseguir agora, enquanto a vontade se inclina ao prazer que ainda esperas obter. '
        'Há conflito entre **atos** determinados. Mas repara na concordância que subsiste até aí. '
        'Para quereres esse prazer, precisas que o entendimento te apresente algo como desejável. '
        'Que razão terias para concluir daí que as duas faculdades se destroem por sua própria constituição?',
    ]
    sixth=next((r for r in rows if 6 in r.get('reasons',[]) and all(t in flat(reason(r['excerpt'],6))
                for t in ('divina bonitas','ternitas','beatitudinem','conservaret animam','contrarietas'))),None)
    if sixth:
        paragraphs.append('A sexta razão segue outra via. Se a Bondade divina comunica a beatitude à alma boa, '
            'mas a Eternidade não a conserva na duração correspondente, uma perfeição divina frustraria a outra. '
            f'Lúlio exclui essa contrariedade. [{sixth["number"]}]')
    paragraphs.append('Prefiro a via da concordância das partes porque ela permite apontar exatamente onde a prova pode ser contestada. '
        'Ainda se deve justificar que toda corrupção natural da alma exigiria essa oposição interna. '
        'E mesmo que te conceda a incorruptibilidade, não te concedi a impossibilidade de Deus aniquilar a criatura. '
        'Seria uma generosidade excessiva da minha parte distribuir existência necessária.')
    return '\n\n'.join(paragraphs)+bibliography(rows)


def bibliography(rows):
    refs=[]
    for r in rows:
        if r.get('reasons'):
            numbers=', '.join(map(str,sorted(r['reasons'])))
            refs.append(('razão ' if len(r['reasons'])==1 else 'razões ')+numbers+f" [{r['number']}]")
    if not refs:return ''
    edition_note=''
    if all('editio moguntina tomo vi ' in flat(r.get('title',''))+' ' for r in rows):
        edition_note=' *Editio Moguntina*, tomo VI.'
        if {r.get('page') for r in rows}=={672,673}:
            edition_note=' *Editio Moguntina*, tomo VI, pp. 9–10 (PDF, pp. 672–673).'
    return '\n\n**Raimundo Lúlio**, *Liber de Anima Rationali*, '+ ' e '.join(refs)+'.'+edition_note


def dialogue(question):
    return (f'Questão em exame — {question}\n'
            'Já temos o argumento. Cria apenas um exemplo espirituoso para a objeção. '
            'Imagina que quero prolongar uma atividade agradável apesar de saber que é imprudente fazê-lo agora. '
            'Escolhe um detalhe concreto de leitura, um enigma ou um doce. '
            'Uma única frase no formato “Queres …, embora saibas que ….” '
            'Sem explicação, título, vocativo ou citações.')


class RepetitionGuard:
    """Detect a recurring sequence of finished prose sentences across tokens."""
    def __init__(self):
        self.tail = ''
        self.repeated = False

    def feed(self, chunk):
        self.tail = (self.tail + chunk)[-6000:]
        if self.repeated or not re.search(r'[.!?\n]',chunk):
            return self.repeated
        sentences = [flat(s) for s in re.split(r'[.!?\n]+',self.tail)[:-1] if s.strip()]
        for end in range(2,len(sentences)+1):
            for width in range(1,min(8,end//2)+1):
                block = sentences[end-width:end]
                if block == sentences[end-2*width:end-width] and sum(map(len,block)) >= 90:
                    self.repeated = True
                    return True
        return False
