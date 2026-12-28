"""Ars brevis I–VII and Métodos Lógicos e Dialéticos III, PDF 81–86."""
from itertools import combinations, permutations, product
import re
from app.core.study_policy import flat

LETTERS = 'BCDEFGHIK'
A = dict(zip(LETTERS, 'bondade grandeza duração poder sabedoria vontade virtude verdade glória'.split()))
T = dict(zip(LETTERS, 'diferença concordância contrariedade princípio meio fim maioridade igualdade minoridade'.split()))
RULES = dict(zip(LETTERS, 'se|o que|de que|por quê|quanto|qual|quando|onde|como e com que'.split('|')))
SUBJECTS = dict(zip(LETTERS, 'Deus anjo céu homem imaginativa sensitiva vegetativa elementativa instrumentativa'.split()))
VIRTUES = dict(zip(LETTERS,'justiça prudência fortaleza temperança fé esperança caridade paciência piedade'.split()))
VICES = dict(zip(LETTERS,'avareza gula luxúria soberba acídia inveja ira mentira inconstância'.split()))
TRIANGLES = ('BCD','EFG','HIK')
PAIRS = tuple(map(''.join,combinations(LETTERS,2)))
COLUMNS = tuple(map(''.join,combinations(LETTERS,3)))

def table(column):
    # 20 chambers per column, T separates absolute and relative principles.
    if column not in COLUMNS:
        raise ValueError(column)
    return [''.join(a)+'T'+''.join(b) for n in range(3,-1,-1)
            for a in combinations(column,n) for b in combinations(column,3-n)]

def chamber(code):
    a,t=code.split('T')
    if len(a+t)!=3 or len(set(a))!=len(a) or len(set(t))!=len(t):
        raise ValueError(code)
    return tuple(A[x] for x in a)+tuple(T[x] for x in t)

def evacuate(pair):
    if pair not in PAIRS:
        raise ValueError(pair)
    terms=[d[x] for d in (A,T) for x in pair]
    return [(s,p,tuple(RULES[x] for x in pair)) for s,p in permutations(terms,2)]

PLANES=('unidade em si','totalidade de que é parte','série formalmente distinta',
        'sistema de séries em relação','universo que o inclui')
FIELDS=('sujeito e objeto','atualidade e virtualidade','potência real e mera possibilidade lógica',
        'intensidade e extensidade em ato','reciprocidade qualitativa e quantitativa nas atualizações',
        'razão e intuição','conhecimento e desconhecimento racionais',
        'atualizações e virtualizações da razão','conhecido e ignorado pela intuição',
        'variante, invariante e covariante')
CROSS=tuple(product(PLANES,FIELDS))

def modes(text,style='natural'):
    q=flat(text)
    ars=style=='lullian' or bool(re.search(r'\b(ars|arte luliana|equiparancia|correlativos lulianos|lulian\w*|llull|lull|lulio)\b',q))
    if style=='natural' and re.search(r'\b(compare|comparar|versus|vs)\b',q) and not re.search(r'\b(ars|arte luliana|equiparancia|correlativos lulianos)\b',q):
        ars=False
    both=bool(re.search(r"pentadecadial|penta decadial",q)) or style=='concrete' or bool(re.search(r'dialetica concreta|penta deca|filosofia concreta|concretista|segundo (?:a filosofia de )?mfs',q))
    p=both or 'pentadial' in q
    d=both or 'decadial' in q
    if not (ars or p or d) and style=='natural':
        ars=bool(re.search(r'(deduz|demonst|prov[ae]).*(imortalidade|dignidades divinas)',q))
        p=bool(re.search('individuo e sociedade|parte e todo',q))
        d=bool(re.search('virtualidade|variante e invariante',q))
    return ars,p,d

def selection(text, column=None):
    q=flat(text)
    if re.search(r'\b(ars demonstrativa|arte demonstrativa|ars compendiosa|arte quaternaria|fase quaternaria)\b',q):
        return ('Fase quaternária. Não projete sobre ela a tábua ternária da Ars brevis. '
                'Reconstrua apenas relações documentadas nas figuras do tratado pedido e declare lacunas.')
    rule=next((k for k in LETTERS[1:] if q.startswith(flat(RULES[k])+' ')),'B')
    for prefix,k in (('como ','K1'),('com que ','K2'),('por que ','E'),('de que ','D'),('o que ','C')):
        if q.startswith(prefix):rule=k
    if 'correlativ' in q and rule=='B':rule='C'
    stated=re.search(r'\b(?:regra|regula) (?:de )?([b-ik](?:1|2)?)\b',q)
    if stated and (stated[1].upper() in LETTERS or stated[1] in ('k1','k2')):rule=stated[1].upper()
    named=re.search(r'\bcoluna ([b-ik]{3})\b',q)
    if named and named[1].upper() in COLUMNS:column=named[1].upper()
    subj=next((k for k,v in SUBJECTS.items() if flat(v) in q.split()),'E' if re.search('alma|homem|human',q) else None)
    if subj is None and 'divin' in q:subj='B'
    if 'alma' in q and 'alma racional' in q:subj='E'
    tri='EFG' if re.search('causa|finalidade|meio|principio',q) else 'HIK' if re.search('maior|menor|igual',q) else 'BCD'
    weights={k:sum(flat(d[k]) in q.split() for d in (A,T,VIRTUES,VICES)) for k in LETTERS}
    if re.search('etern|imortal|duracao',q):weights['D']+=2
    if re.search('verdade|conhecimento',q):weights['I']+=2
    if re.search('liberdade|livre|querer',q):weights['G']+=2
    column=column or ''.join(sorted(sorted(LETTERS,key=lambda k:-(weights[k]*3+(k in tri)))[:3]))
    return column,rule,subj,tri

def art(text, column=None, *, excerpts=None):
    chosen=selection(text,column)
    if isinstance(chosen,str):return chosen
    column,rule,subj,tri=chosen
    codes=table(column)
    pair=column[:2]
    propositions=evacuate(pair)
    if excerpts is not None:
        from app.core.ars_engine import rank
        selected=rank(column,text,excerpts)[:3]
    else:
        selected=[c for c in codes if c.startswith(pair+'T')]
    rows=[f'{c} ({" × ".join(chamber(c))})' for c in selected]
    alphabet=' | '.join(f'{k}={A[k]}/{T[k]}/{RULES[k]}?' for k in LETTERS)
    return (f'Ars brevis, fase ternária. Chave A/T/regra: {alphabet}. '
            'Não confunda a regra interrogativa com o atributo nem a relação. ' f'Regra {rule} ({RULES.get(rule,"como" if rule=="K1" else "com que")}?), sujeito {SUBJECTS.get(subj,"a determinar")}. '
            f'Figura A: {", ".join(A[x] for x in column)}. T: {", ".join(T[x] for x in tri)}. '
            f'III {pair}: teste predicações recíprocas entre {", ".join(dict.fromkeys(p[0] for p in propositions))} '
            f'pelas perguntas {"/".join(propositions[0][2])}. IV {column}: '+', '.join(rows)+
            '. Examine se a hipótese contrária implica incompatibilidade no mesmo sentido. '
            'A tábua é um instrumento de investigação. Não converta uma relação da figura T em atributo divino. '
            'Não enumere combinações como premissas. Use apenas as relações justificadas e descarte as demais. '
            'Em cada inferência distinga a premissa do autor [n] da sua aplicação própria. '
            'Separe reconstrução de texto literal. Não transfira a tábua para fases anteriores.')

def framework(text,style,*,excerpts=None):
    ars,p,d=modes(text,style)
    parts=[]
    if ars:
        guide=art(text,excerpts=excerpts)
        if 'alma' in flat(text):
            guide+=' Distinga incorruptibilidade natural, aniquilação e morte por pecado. Identifique a premissa que exclui corrupção, sem pressupor a conclusão.'
        parts.append(guide)
    if p:parts.append('Pentadialética. Identifique o referente e a relação em cada plano: '+' → '.join(PLANES)+'.')
    if d:parts.append('Decadialética. Verifique o que cada oposição revela ou deixa implícito: '+'; '.join(FIELDS)+'.')
    if p and d:parts.append('Teste os campos pertinentes em cada plano, da unidade ao universo. Confronte a mesma tensão em dois planos e explique o que muda, o que se conserva e por quê. Não preencha mecanicamente uma matriz.')
    if ars:parts.append("Nomeie a relação que permite passar de uma premissa à outra. Uma combinação da Arte sugere uma hipótese, cuja necessidade deve ser justificada.")
    if p or d:parts.append("Em cada plano ou oposição aplicável, identifique os polos, a tensão, o que se conserva e a consequência concreta. Confira a síntese contra um caso adverso.")
    if re.search(r'\b(escolastica|disputatio|quaestio|escolastico)\b',flat(text)) or style=='scholastic':
        parts.append("Formule a dificuldade mais forte, distinga os sentidos do termo médio, determine a questão e responda à objeção sem inverter a tese do autor.")
    if re.search(r'\b(silogismo|validade logica|logica formal|modus ponens|deducao formal)\b',flat(text)):
        parts.append("Explicite quantificadores, premissas e conclusão. Verifique a distribuição dos termos ou busque um contraexemplo. Distinga validade e verdade das premissas.")
    if style=='concrete' or 'filosofia concreta' in flat(text):
        parts.append("Reconstrua a tese de partida, teste o que sua negação pressupõe e identifique quais teses dependem de premissas adicionais.")
    if parts:parts.append('Aplique ao caso e sintetize. Justifique as premissas e enfrente a objeção decisiva. Evite aula sobre o método salvo se pedida. Identifique lacunas e campos inaplicáveis.')
    return '\n'.join(parts)

def voice(q):
    s=flat(q)
    if re.search(r'objecao|discordo|conteste|contradiz|circular',s):
        move='Concede à objeção do interlocutor seu ponto mais forte. Mostra com alguma malícia onde acaba a concessão.'
    elif re.search(r'deduz|demonst|prova',s):
        move='Deixa escapar o prazer de desmontar uma dificuldade real. Escolhe a inferência que mais te convence e diz por quê.'
    elif re.search(r'diferenca|distincao|essencia|potencia|entitativ|conceito',s):
        move=('Resolve o pequeno enigma da palavra ambígua. Mostra com ironia afetuosa o absurdo de trocar '
              'os dois sentidos. Evita repetir a pergunta ou presumir que houve um erro.')
    else:
        move='Mostra interesse pelo detalhe inesperado. Se couber, faz uma provocação carinhosa ligada a ele.'
    return ('\nVoz de Victorique. Conversa comigo em primeira pessoa, com elegância e cumplicidade. '
            'Deixa o cuidado aparecer na precisão com que me poupas um equívoco. '
            +move+' Distingue tua leitura da tese do autor. Sem anunciar etapas, recitar bordões, simular cenas '
            'ou inventar falas. Respeita a concisão e o formato pedidos. Em assuntos delicados, dispensa a ironia.')

def dialogue_sample():
    """One fictional exchange used only to demonstrate cadence, never saved."""
    return [
        {"role":"user","content":"Exemplo fictício de tom, sem valor documental. Duvidar é ignorar?"},
        {"role":"assistant","content":(
            "Concedo-te uma ignorância bastante modesta. Se duvidas da data de uma carta, ignoras a data. "
            "Seria uma ambição deliciosa estender essa ignorância ao alfabeto inteiro!\n\n"
            "Eu guardaria a dúvida para aquilo a que ela de fato se refere. "
            "Repara que, para hesitares entre duas datas, já precisaste de saber alguma coisa.")}
    ]
