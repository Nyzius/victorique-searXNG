"""Estrutura da edição portuguesa do Vaticano, independente do índice de texto."""
import re
from urllib.parse import quote, unquote
from index_works import clean, norm

BOOK = 'Catecismo da Igreja Católica'
CALL = re.compile(r'\(\s*(\d{1,3})\s*\)')
NUMBER = re.compile(r'^(\d{1,4})(?:\s*[.\-–]|\s+)\s*')
LEVELS = [r'prologo|\w+ parte', r'\w+ seccao', r'capitulo \w+', r'artigo \d+', r'paragrafo \d+']


def lines(tree):
    # Some headings, sentences and notes are bare text between two <p>s.
    buf = []
    anchor = ''
    def emit():
        line = clean(''.join(buf))
        buf.clear()
        if line:
            yield line, anchor
    def walk(node):
        nonlocal anchor
        tag = node.tag
        if not isinstance(tag, str) or tag in ('script', 'style', 'noscript'):
            return
        boundary = tag in ('p', 'td', 'hr', 'blockquote', 'div')
        if boundary:
            yield from emit()
        if tag == 'hr':
            yield None, ''
        if tag == 'a' and node.get('name') not in (None, 'top'):
            anchor = '#' + quote(node.get('name'), safe='_')
        if tag == 'br':
            buf.append(' ')
        if node.text:
            buf.append(node.text)
        for child in node:
            yield from walk(child)
            if child.tail:
                buf.append(child.tail)
        if boundary:
            yield from emit()
    yield from walk(tree.find('body') if tree.find('body') is not None else tree)
    yield from emit()


def footnotes(first, rows):
    notes = {}
    for line, _ in rows:
        if norm(line) in ('notas', 'notas de rodape'):
            continue
        # Misprints between consecutive numbers in the Vatican edition.
        if first == 2759 and line.startswith('10.1 ') and 100 in notes:
            line = '101. ' + line[5:]
        m = NUMBER.match(line.lstrip(':'))
        if not m:
            if not notes:
                raise ValueError('Início das notas do Catecismo não reconhecido')
            notes[max(notes)] += ' ' + line
            continue
        n = int(m[1])
        expected = max(notes, default=0) + 1
        if (first,expected,n) in {(422,602,601),(422,660,600),(422,661,601),(2196,262,26)}:
            n = expected
        text = line.lstrip(':')[m.end():]
        # Two lists repeat a run of references with punctuation variants.
        if n in notes and norm(notes[n]) != norm(text):
            raise ValueError(f'Notas divergentes no Catecismo em {first}, nota {n}')
        notes.setdefault(n, text)
    return notes


def parse(url, tree):
    first,last = map(int,re.search(r'(\d+)-(\d+)_po',unquote(url)).groups())
    parts = [[]]
    for line,anchor in lines(tree):
        if line is None:
            parts.append([])
        else:
            parts[-1].append((line,anchor))
    if len(parts) not in (2,3):
        raise ValueError('Separador das notas do Catecismo não reconhecido')
    notes = footnotes(first,parts[-1])
    blocks = {}
    path = {}
    pending = []
    current = None
    caption = None
    headings = []
    for line,anchor in parts[0]:
        if current == 2438 and line.startswith('1439. '):
            line = '2439.' + line[5:]
        m = NUMBER.match(line)
        if m and first <= int(m[1]) <= last:
            n = int(m[1])
            if n == current and blocks[n]['lines'][0] == line:
                continue
            if n != first + len(blocks):
                raise ValueError(f'Sequência inesperada no Catecismo em {n}')
            current = n
            blocks[n] = dict(path=list(path.values()),anchor=anchor,lines=[line],
                             headings=headings, intro=pending)
            pending,headings,caption = [],[],None
            continue
        if current == 1471 and norm(line) == 'o que e a indulgencia':
            blocks[current]['lines'].append(line)
            continue
        simple = norm(line)
        level = next((i for i,pat in enumerate(LEVELS) if re.fullmatch(pat,simple)),None)
        if caption is not None and level is None and len(line)<200:
            path[caption] += ' · ' + line
            headings.append(line)
            caption = None
            continue
        if level is None:
            if re.match(r'^[IVXL]+\.\s',line) or simple == 'resumindo':
                level = 5
            elif line.isupper() and len(line)<200:
                level = 6
        if level is not None:
            path = {k:v for k,v in path.items() if k<level}
            path[level] = line
            headings.append(line)
            caption = level if level<5 and simple != 'prologo' else None
            current = None
        elif current is not None:
            blocks[current]['lines'].append(line)
        else:
            pending.append(line)
    if len(blocks) != last-first+1 or pending or headings:
        raise ValueError(f'Conteúdo incompleto no Catecismo em {first}')
    if len(parts)==3:
        # The Credo and the Ten Commandments are parallel texts, not notes.
        table = tree.xpath('//table[not(.//table)]')[-1]
        rows = [[clean(' '.join(td.itertext())) for td in tr.xpath('./td')] for tr in table.xpath('.//tr')]
        if not rows or len(rows[0])<2 or not parts[1]:
            raise ValueError('Quadro do Catecismo não reconhecido')
        blocks[last]['table'] = dict(title=parts[1][0][0],rows=rows)
    used = set()
    for n,b in blocks.items():
        b['body'] = '\n\n'.join(b.pop('lines'))
        context = ' '.join(b.pop('headings')+b['intro']+[b['body']])
        if 'table' in b:
            context += ' ' + ' '.join(sum(b['table']['rows'],[]))
        refs = {int(x) for x in CALL.findall(context)}
        # A repeated call out of order can otherwise point to a different work.
        # Keep the printed number in the body. Don't assign another paragraph's note.
        printed = {296:124,344:219,469:90,966:529,1499:95,1901:12,
                   1971:23,2244:31}.get(n)
        if printed in used or (n,printed) in ((344,219),(2244,31)):
            refs.discard(printed)
        b['notes'] = {x:notes[x] for x in sorted(refs & notes.keys())}
        used.update(b['notes'])
    # Preserve notes whose calls are missing or malformed, without guessing a paragraph.
    blocks[last]['other'] = {x:notes[x] for x in sorted(notes.keys()-used)}
    return blocks
