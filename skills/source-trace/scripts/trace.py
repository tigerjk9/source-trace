#!/usr/bin/env python3
"""Find every number, quote and name of an article in its source PDFs, with the page and the spot.
Needs only Python 3.9+ and poppler (pdftotext, pdftoppm). Nothing is sent anywhere.

  trace.py scan article.md source.pdf [more.pdf ...] --out DIR   writes DIR/sheet.md and DIR/trace.json
  trace.py find DIR "words to look for"                          finds claims that carry no number
  trace.py report DIR                                            reads DIR/verdicts.json, writes DIR/report.html

Output is Korean for a Korean article and English otherwise (scan --lang en|ko to choose).
"Found" only means the number is in the source, not that the sentence is right. Someone has to read the context.
"""
import argparse, base64, difflib, html, json, re, shutil, subprocess, sys, tempfile, unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path

WORDS = {w: i for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split())}
WORDS.update(thirty=30, forty=40, fifty=50, sixty=60, seventy=70, eighty=80, ninety=90)
UNIT = {a + b: x * y for a, x in {'': 1, '십': 10, '백': 100, '천': 1000}.items() for b, y in {'만': 10**4, '억': 10**8, '조': 10**12}.items()} | {'': 1, '백': 100, '천': 1000}
KO = '[십백천]?[조억만]|[백천]'
BIG = {'thousand': 10**3, 'million': 10**6, 'billion': 10**9, 'k': 10**3, 'm': 10**6, 'bn': 10**9}
NUM = r'\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\.\d+|\d+'
LANG = 'en'
SAY = {
    'unreadable': ('{f}: 이 PDF를 읽지 못했다. 내려받기 실패 화면이 저장됐거나 암호가 걸렸을 수 있으니 파일을 열어 본다.', '{f}: cannot read this PDF. Open it: it may be a saved error page or need a password.'),
    'poppler': ('poppler 가 없다. macOS: brew install poppler / Ubuntu: apt install poppler-utils / Windows: winget install oschwartz10612.Poppler', 'poppler is missing. macOS: brew install poppler / Ubuntu: apt install poppler-utils / Windows: winget install oschwartz10612.Poppler'),
    'scanned': ('{f}: 글자가 거의 없다(스캔본). OCR 한 PDF로 다시 한다.', '{f}: almost no text (a scan). Run OCR on the PDF first.'),
    'bare': ('%로는 나오지 않고 같은 숫자만 있다. 표 제목에 %가 있는지 본다', 'found only without a percent sign. Check whether the table heading carries it'),
    'close': ('비슷한 값: ', 'close values: '),
    'made': ('계산한 값일 수 있음: ', 'could be computed: '),
    'lack': ('원문에 없는 낱말: ', 'words not in the source: '),
    'shape': ('낱말은 있으나 이 모양으로는 없음', 'the words are there, but not in this form'),
    'nothing': ('닮은 문장도 없음', 'no similar sentence either'),
    'away': ('이 문장의 다른 숫자는 {p}쪽에 모여 있는데 이 숫자는 그 자리에 없다', 'the other numbers of this sentence sit together on page {p}, this one is not there'),
    'there': ('그 자리에 있는 숫자: {n}', 'numbers at that spot: {n}'),
    'general': ('글 전체에 대해', 'About the whole text'),
    'badgeneral': ('general 은 문장들의 목록으로 적는다', '"general" must be a list of sentences'),
    'title': ('# 대조표: {n}', '# Trace sheet: {n}'),
    'warn': ("'원문에 있음'은 그 숫자나 말이 있다는 뜻뿐이다. 문맥을 읽고 글의 말과 같은 뜻인지 정한다.", '"in the source" only means the number or phrase occurs there. Read the context and decide whether it says the same thing.'),
    'line': ('{n}줄', 'line {n}'),
    'total': (', 모두 {n}곳', ', {n} places'),
    'src': ('원문{k} {p}쪽', 'source{k} p. {p}'),
    'again': ('위와 같은 자리', 'same spot as above'),
    'noclue': ('숫자도 인용도 없다. 원문 주장이면 find 로 찾아 근거 문장을 적고, 글쓴이의 생각이면 own 으로 둔다.', "no number or quote. If it reports the source, use find and record the evidence; if it is the writer's own thought, mark it own."),
    'summary': ('문장 {n}개', '{n} sentences'),
    'plainone': ('숫자 없는 문장 {n}', 'without numbers {n}'),
    'words': ('{a}/{b}낱말', '{a}/{b} words'),
    'notfound': ('이 낱말들이 모여 나오는 자리가 없다. 원문이 쓸 법한 다른 낱말로 다시 찾는다(숫자는 twenty-five 처럼 글자로도).', 'These words do not occur together. Try other words the source might use (numbers also as words: twenty-five).'),
    'badjson': ('verdicts.json 을 읽지 못했다: {e}', 'cannot read verdicts.json: {e}'),
    'noverdict': ('{u}: 판정이 없거나 모르는 말이다', '{u}: no verdict, or an unknown one'),
    'nonote': ('{u}: 까닭(note)을 적는다', '{u}: give the reason in "note"'),
    'unknown': ('{u}: 이 글에 없는 문장 번호다', '{u}: no such sentence in this article'),
    'noevidence': ("{u}: evidence 가 {p}쪽에 글자 그대로 없다", '{u}: the evidence is not on page {p} word for word'),
    'needevidence': ("{u}: '맞음'이면 근거 문장(page, evidence)을 적는다", '{u}: "ok" needs page and evidence'),
    'stopped': ('보고서를 만들지 않았다.', 'No report was written.'),
    'nospot': ('원문에서 보여 줄 자리가 없습니다.', 'There is no spot in the source to show.'),
    'fix': ('고칠 말: ', 'Change to: '),
    'head': ('원문 대조: {n}', 'Checked against the source: {n}'),
    'lead': ('글의 말과 원문의 그 자리를 나란히 놓았습니다. 고쳐야 할 것이 먼저 나옵니다.', 'Each sentence sits next to its place in the source. What needs fixing comes first.'),
    'mine': ('글쓴이의 말로 넘긴 문장이다. 원문이 한 말이 섞여 있지 않은지 다시 읽는다.', "These were passed as the writer's own words. Read them again: does any of them report the source?"),
}


def say(key, **kw):
    return SAY[key][LANG == 'en'].format(**kw)


TAIL = re.compile(r'^#{1,4}\s*(\d+\.\s*)?(출처|참고\s*문헌|참고\s*자료|references|sources|bibliography)\b', re.I)


def norm(s):
    s = unicodedata.normalize('NFKC', s)
    return s.translate({0x2212: '-', 0x2010: '-', 0x2011: '-', 0x2012: '-', 0x2013: '-', 0x2014: '-', 0x2018: "'", 0x2019: "'", 0x201c: '"', 0x201d: '"', 0xad: None})


def dec(s):
    try:
        return Decimal(s.replace(',', ''))
    except InvalidOperation:
        return None


def plain(d):
    return format(d.normalize(), 'f') if d == d.to_integral() else format(d, 'f')


MYRIAD = re.compile(rf'(?<![\d.,])((?:{NUM})\s*(?:{KO})(?:\s*(?:{NUM})\s*(?:{KO}))*(?:\s*(?:{NUM}))?)(?=\s*[가-힣%]|\b|$)')


def myriad(s):
    """3만 2천 → 32000"""
    return sum((dec(a) * UNIT[u] for a, u in re.findall(rf'({NUM})\s*((?:{KO})?)', s)), Decimal(0))


# ---------- 원문 ----------
def read_pdf(path):
    if not shutil.which('pdftotext') or not shutil.which('pdftoppm'):
        sys.exit(say('poppler'))
    got = subprocess.run(['pdftotext', '-bbox-layout', '-enc', 'UTF-8', str(path), '-'], capture_output=True)
    if got.returncode:
        sys.exit(say('unreadable', f=path))
    out = got.stdout.decode('utf-8', 'replace')
    pages = []
    for m in re.finditer(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', out, re.S):
        text, spans, glue = '', [], False
        for line in re.findall(r'<line [^>]*>(.*?)</line>', m[3], re.S):
            ws = [(tuple(map(float, w[:4])), norm(html.unescape(w[4]))) for w in re.findall(r'<word xMin="([\d.-]+)" yMin="([\d.-]+)" xMax="([\d.-]+)" yMax="([\d.-]+)">(.*?)</word>', line, re.S)]
            for i, (box, w) in enumerate(ws):
                if not glue and text:
                    text += ' '
                glue = False
                if i == len(ws) - 1 and re.search(r'[a-z]-$', w):  # 줄 끝에서 끊긴 낱말을 잇는다
                    w, glue = w[:-1], True
                spans.append((len(text), len(text) + len(w), box))
                text += w
        pages.append({'w': float(m[1]), 'h': float(m[2]), 'text': text, 'spans': spans})
    return pages


def boxes(page, a, b):
    """글자 범위를 줄마다 하나의 네모로"""
    rows = []
    for s, e, (x0, y0, x1, y1) in page['spans']:
        if s < b and e > a:
            if rows and abs(rows[-1][1] - y0) < 4 and x0 >= rows[-1][0] - 2:
                rows[-1] = [rows[-1][0], min(rows[-1][1], y0), x1, max(rows[-1][3], y1)]
            else:
                rows.append([x0, y0, x1, y1])
    return [[round(v, 1) for v in r] for r in rows]


def sides(page):
    """글이 차지한 왼쪽과 오른쪽. 보고서에서 여백을 잘라 글자를 키운다"""
    xs, ends = sorted(b[0] for *_, b in page['spans']), sorted(b[2] for *_, b in page['spans'])
    if not xs:
        return [0, page['w']]
    n = len(xs)
    return [max(0, round(xs[n // 50] - 14, 1)), min(page['w'], round(ends[n - 1 - n // 50] + 14, 1))]


def source_numbers(pages):
    for p, page in enumerate(pages):
        t = page['text']
        for m in re.finditer(rf'(?<![\w.,])(-?)({NUM})(?![\d])(\s?%|\s?퍼센트|\s(?:percent|per cent|percentage points?)\b|\s?(?:thousand|million|billion)\b)?', t, re.I):
            v, tail = dec(m[2]), (m[3] or '').strip().lower()
            if v is None or re.match(r'0\d', m[2]):
                continue
            yield {'v': v * BIG.get(tail, 1), 'pct': tail.startswith(('%', 'per', '퍼')), 'dp': len(m[2].split('.')[1]) if '.' in m[2] else 0, 'p': p, 'a': m.start(), 'b': m.end(), 'raw': m[0].strip()}
        for m in re.finditer(MYRIAD, t):
            yield {'v': myriad(m[1]), 'pct': False, 'dp': 0, 'p': p, 'a': m.start(), 'b': m.end(), 'raw': m[0].strip()}
        for m in re.finditer(r'\b([A-Za-z]+)(?:-([a-z]+))?\b', t):
            a, b = m[1].lower(), (m[2] or '').lower()
            if a in WORDS and (not b or (WORDS[a] >= 20 and 0 < WORDS.get(b, 0) < 10)):
                yield {'v': Decimal(WORDS[a] + WORDS.get(b, 0)), 'pct': False, 'dp': 0, 'p': p, 'a': m.start(), 'b': m.end(), 'raw': m[0]}


# ---------- 글 ----------
def read_article(path):
    """(줄 번호, 본문, 제목인가) 목록. 머리말·코드·그림·주소·출처 목록은 뺀다"""
    raw = Path(path).read_text(encoding='utf-8').splitlines()
    out, i, code = [], 0, False
    if raw and raw[0].strip() == '---':
        end = next((k for k in range(1, len(raw)) if raw[k].strip() == '---'), 0)
        for k in range(1, end):  # 제목과 요약도 독자가 읽는 말이다
            m = re.match(r'(title|description|subtitle):\s*(.+)', raw[k])
            if m:
                out.append((k + 1, norm(m[2].strip().strip('"\'')), m[1] == 'title'))
        i = end + 1
    for n in range(i, len(raw)):
        s = raw[n]
        if s.lstrip().startswith(('```', '~~~')):
            code = not code
            continue
        if TAIL.match(s.strip()):
            break
        if code:
            continue
        s = re.sub(r'!\[[^\]]*\]\([^)]*\)|<[^>]+>|\{%.*?%\}|\{:.*?\}', ' ', s)
        s = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', s)
        s = re.sub(r'https?://\S+|\b10\.\d{4,}/\S+|arXiv:\s*\S+', ' ', s)
        s = norm(re.sub(r'[*`]{1,3}|(?<![\w])_{1,2}(?=\S)|(?<=\S)_{1,2}(?![\w])', '', s))
        s = re.sub(r'^\s*(?:#{1,6}\s*)?(?:[-+]\s+)?(?:\(\d{1,2}\)|\d{1,2}[.)])\s+', '', re.sub(r'^\s*#{1,6}\s*', '', s))  # 차례 번호
        if s.strip(' |-:'):
            out.append((n + 1, s.strip(), raw[n].lstrip().startswith('#')))
    return out


def split(s):
    """문장의 (처음, 끝). 표는 한 줄이 한 문장"""
    if s.startswith('|'):
        return [(0, len(s))]
    cuts = [m.end() for m in re.finditer(r'[.!?。]["\')\]]*\s+(?=\S)', s) if not re.search(r'\b(?:al|vs|Fig|Eq|No|pp?|cf|e\.g|i\.e|Dr|Mr|Ms|St)\.\s+$', s[:m.end()])]
    return list(zip([0] + cuts, cuts + [len(s)]))


def cell(s, a, b):
    """표의 줄이면 그 칸과 줄 이름만. 짝이 되는 숫자를 고를 때 쓴다"""
    if not s.startswith('|'):
        return s
    return s[:s.find('|', 1)] + ' ' + s[s.rfind('|', 0, a) + 1:(s.find('|', b) + 1 or len(s) + 1) - 1]


def clues(s, korean):
    """한 줄에서 원문과 맞대 볼 것: 숫자, 인용, 한국어 글 속의 영어 이름"""
    quotes = [m for m in re.finditer(r'"([^"]{8,600})"', s)]
    names = []
    if korean:  # 이름에 붙은 번호(GPT-5.5)는 숫자가 아니라 이름으로 본다
        one = r"[A-Za-z][\w'&-]*(?:\.[\w-]+)*"
        names = [m for m in re.finditer(rf"(?<![\w.]){one}(?: (?:{one}|\d+\.\d+(?![\d%])))*", s, re.A) if not any(q.start() <= m.start() < q.end() for q in quotes)]
    taken = [m.span() for m in names]
    for m in re.finditer(MYRIAD, s):
        taken.append(m.span())
        yield m, {'kind': 'number', 'raw': m[1].strip(), 'v': myriad(m[1]), 'pct': False, 'dp': 0, 'loose': True}
    for m in re.finditer(rf'(?<![\d.,A-Za-z])({NUM})(?!\d)(\s?(?:%p?|퍼센트|percent|per cent|thousand|million|billion)(?![A-Za-z]))?', s, re.I):
        if not any(a <= m.start() < b for a, b in taken):
            tail = (m[2] or '').strip().lower()
            yield m, {'kind': 'number', 'raw': m[0].strip(), 'v': dec(m[1]) * BIG.get(tail, 1), 'pct': tail.startswith(('%', 'per', '퍼')), 'dp': len(m[1].split('.')[1]) if '.' in m[1] else 0}
    for m in re.finditer(r'(?<![\w-])([A-Za-z]+)(?:-([a-z]+))?(?![\w-])(\s(?:percent|per cent)\b)?', '' if korean else s):
        a, b = m[1].lower(), (m[2] or '').lower()
        if a in WORDS and a not in ('zero', 'one') and (not b or (WORDS[a] >= 20 and 0 < WORDS.get(b, 0) < 10)):
            yield m, {'kind': 'number', 'raw': m[0], 'v': Decimal(WORDS[a] + WORDS.get(b, 0)), 'pct': bool(m[3]), 'dp': 0}
    for m in quotes:
        latin = len(re.findall(r'[A-Za-z]{2,}', m[1]))
        if latin >= 4 and latin * 3 > len(re.findall(r'[가-힣]+', m[1])):
            yield m, {'kind': 'quote', 'raw': m[1]}
        elif len(re.findall(r'[가-힣]', m[1])) >= 12:
            yield m, {'kind': 'translated', 'raw': m[1]}
    for m in names:
        w = m[0].strip(" .-'")
        if len(w) >= 3 and not re.fullmatch(r'(?:et al|vs|One|pdf|http\w*)', w, re.I):
            yield m, {'kind': 'term', 'raw': w}


# ---------- 맞대기 ----------
def near(claim, x):
    """같음 · 반올림 · 다름"""
    v, s = claim['v'], x['v']
    pairs = [(v, s, claim['dp'])]
    if claim['pct'] and not x['pct']:
        pairs.append((v, s * 100, claim['dp']))       # 43% 와 .43
    if x['pct'] and not claim['pct'] and v <= 1:
        pairs.append((v * 100, s, max(claim['dp'] - 2, 0)))
    for a, b, dp in pairs:
        if a == b:
            return 'same'
        if abs(a - b) <= Decimal(1).scaleb(-dp) / 2 and a != 0:
            return 'rounded'
        if claim.get('loose') and b and abs(a - b) / b < Decimal('0.03'):
            return 'rounded'
    return None


def context(page, a, b, r=170):
    t = page['text']
    return ('…' if a > r else '') + t[max(0, a - r):a] + '[[' + t[a:b] + ']]' + t[b:b + r] + ('…' if b + r < len(t) else '')


def spots(phrase, low, edge=''):
    """구절이 나오는 자리들. 한국어 PDF 는 줄 끝에서 낱말 가운데가 끊기므로 빈칸을 따지지 않는다"""
    want = re.sub(r'\s+', ' ', phrase).lower().strip()
    pat = r'\s*'.join(map(re.escape, want.replace(' ', ''))) if re.search('[가-힣]', want) else re.escape(want)
    return re.finditer(edge + pat, low) if want else iter(())


def look(c, near_text, docs, nums):
    """한 실마리를 원문 전체에서 찾는다 → (상태, 자리들, 힌트)"""
    hits, hint = [], ''
    if c['kind'] == 'number':
        others = [v for v in (dec(m) for m in re.findall(NUM, near_text)) if v is not None and v != c['v']]
        terms = {w.lower() for w in re.findall(r'[A-Za-z]{3,}', near_text)}
        for k, x in nums:
            how = near(c, x)
            if how:
                bare = c['pct'] and not x['pct'] and abs(x['v'] * 100 - c['v']) > 1  # 18% 를 찾는데 그냥 18
                t = docs[k]['pages'][x['p']]['text']
                around = t[max(0, x['a'] - 260):x['b'] + 260]
                have, tight = {dec(m) for m in re.findall(NUM, around)}, t[max(0, x['a'] - 70):x['b'] + 70].split()
                chart = sum(bool(re.fullmatch(r'[-\d.,%]+|.{1,2}', w)) for w in tight) * 2 > len(tight)  # 그래프 눈금이나 표는 본문보다 뒤로
                score = 3 * sum(o in have or o / 100 in have for o in others) + sum(w in around.lower() for w in terms) + 2 * (how == 'same') - 3 * (x['pct'] != c['pct']) - 4 * chart
                hits.append([score - 6 * bare, 'bare' if bare else how, k, x['p'], x['a'], x['b']])
        if hits and all(h[1] == 'bare' for h in hits):
            return 'apart', hits, say('bare')
        if hits:
            small = c['v'] <= 12 and c['v'] == c['v'].to_integral() and not c['pct']
            return 'weak' if small else max(hits)[1], hits, ''
        close = sorted({(abs(x['v'] - c['v']), x['raw']) for _, x in nums if x['pct'] == c['pct'] and c['v'] and abs(x['v'] - c['v']) / c['v'] < Decimal('0.1')})[:4]
        pool = [v for v in others if v]
        made = [f'{plain(a)} {s} {plain(b)}' for i, a in enumerate(pool) for b in pool[i + 1:] for s, r in (('+', a + b), ('-', abs(a - b))) if r == c['v']][:2]
        if c['pct'] and any(x['pct'] and x['v'] == 100 - c['v'] for _, x in nums):
            made.append(f"100 - {plain(100 - c['v'])}")
        return 'missing', [], '; '.join(filter(None, [close and say('close') + ', '.join(r for _, r in close), made and say('made') + ', '.join(dict.fromkeys(made))]))
    if c['kind'] == 'translated' and not any(d['hangul'] for d in docs):
        return 'translated', [], ''
    want = re.sub(r'\s+', ' ', c['raw']).lower().strip(' .,')
    edge = r'(?<![a-z])' if c['kind'] == 'term' else ''
    pages = [(k, p, page['text'], page['text'].lower()) for k, d in enumerate(docs) for p, page in enumerate(d['pages'])]
    for k, p, t, low in pages:
        hits += [[5, 'same', k, p, m.start(), m.end()] for m in spots(want, low, edge)]
    if hits:
        return 'same', hits, ''
    if c['kind'] == 'term':
        lack = [w for w in re.findall(r'[a-z]{4,}', want) if not any(w in low for *_, low in pages)]
        return 'missing', [], say('lack') + ', '.join(lack) if lack else say('shape')
    ws, best = want.split(), (0, None)  # 인용: 가장 닮은 자리
    for k, p, t, low in pages:
        toks = [m.span() for m in re.finditer(r'\S+', low)]
        flags = [low[a:b].strip('.,;:()"') in ws for a, b in toks]
        for i in range(max(1, len(toks) - len(ws) + 1)):
            if toks and sum(flags[i:i + len(ws)]) * 2 > len(ws):
                a, b = toks[i][0], toks[min(i + len(ws), len(toks)) - 1][1]
                q = difflib.SequenceMatcher(None, ws, low[a:b].split()).ratio()
                if q > best[0]:
                    best = (q, [q * 5, 'differs', k, p, a, b])
    return ('differs', [best[1]], '') if best[0] >= 0.6 else ('missing', [], say('nothing'))


def gather(items, nums):
    """한 문장의 숫자들이 함께 모인 자리를 찾고, 거기 없는 숫자를 가려낸다"""
    ns = [i for i in items if i['kind'] == 'number' and i['hits'] and i['status'] != 'weak']
    if len({i['raw'] for i in ns}) < 3:
        return
    best, spot = 0, None
    for i in ns:
        for h in i['hits']:
            n = len({j['raw'] for j in ns if any(g[1] != 'bare' and g[2:4] == h[2:4] and abs(g[4] - h[4]) < 400 for g in j['hits'])})
            if n > best:
                best, spot = n, h
    if best < 2 or best * 2 <= len({i['raw'] for i in ns}):
        return
    for i in items:
        if i['kind'] == 'number' and i['status'] == 'missing':  # 틀린 숫자 대신 들어갈 만한 것
            mine, dp = {x['raw'] for x in items}, len(i['raw'].rstrip('%').partition('.')[2])
            there = [x['raw'] for k, x in nums if (k, x['p']) == tuple(spot[2:4]) and abs(x['a'] - spot[4]) < 400 and x['dp'] == dp and x['raw'] not in mine]
            if there:
                i['hint'] = '; '.join(filter(None, [i['hint'], say('there', n=', '.join(dict.fromkeys(there[:5])))]))
        here = [h for h in i['hits'] if h[1] != 'bare' and h[2:4] == spot[2:4] and abs(h[4] - spot[4]) < 400]
        for h in here:
            h[0] += 20
        if i in ns and not here:
            i['status'], i['hint'] = 'apart', say('away', p=spot[3] + 1)


RANK = {'missing': ('원문에 없음', 'not in the source'), 'differs': ('인용이 다름', 'quote differs'), 'apart': ('딴 자리에만 있음', 'only elsewhere'), 'translated': ('번역 인용', 'translated quote'), 'rounded': ('반올림하면 같음', 'same when rounded'), 'same': ('원문에 있음', 'in the source'), 'weak': ('흔한 작은 수', 'common small number'), 'none': ('실마리 없음', 'no clue')}


def scan(art, pdfs, out, lang=None):
    global LANG
    LANG = lang or ('ko' if re.search('[가-힣]', Path(art).read_text(encoding='utf-8')) else 'en')
    docs = [{'file': str(p), 'pages': read_pdf(p)} for p in pdfs]
    for d in docs:
        if sum(len(p['text']) for p in d['pages']) < 50 * len(d['pages']):
            sys.exit(say('scanned', f=d['file']))
        d['hangul'] = len(re.findall('[가-힣]', ''.join(p['text'] for p in d['pages']))) > 100
    nums = [(k, x) for k, d in enumerate(docs) for x in source_numbers(d['pages'])]
    units, count, order = [], 0, list(RANK)
    for n, s, head in read_article(art):
        found = list(clues(s, bool(re.search('[가-힣]', s))))
        for a, b in split(s):
            items, seen = [], set()
            for m, c in found:
                if a <= m.start() < b and (c['kind'], c['raw'].lower()) not in seen:
                    seen.add((c['kind'], c['raw'].lower()))
                    st, hits, hint = look(c, cell(s[a:b], m.start() - a, m.end() - a), docs, nums)
                    items.append({'kind': c['kind'], 'raw': c['raw'], 'status': st, 'hint': hint, 'hits': hits})
            if head and not items:
                continue
            gather(items, nums)
            for i in items:
                count += 1
                i['hits'].sort(key=lambda h: (h[1] == 'bare', -h[0], h[2], h[3], h[4]))
                i.update(id=f'c{count:02d}', total=len(i['hits']), hits=[{'doc': k, 'page': p + 1, 'how': how, 'text': context(docs[k]['pages'][p], x, y), 'boxes': boxes(docs[k]['pages'][p], x, y)} for _, how, k, p, x, y in i['hits'][:4]])
            units.append({'id': f's{len(units) + 1:02d}', 'line': n, 'text': s[a:b].strip(), 'status': min((i['status'] for i in items), key=order.index, default='none'), 'items': items})
    out.mkdir(parents=True, exist_ok=True)
    (out / 'trace.json').write_text(json.dumps({'lang': LANG, 'article': str(Path(art).resolve()), 'sources': [{'file': str(Path(d['file']).resolve()), 'sizes': [[p['w'], p['h'], *sides(p)] for p in d['pages']]} for d in docs], 'units': units}, ensure_ascii=False, indent=1), encoding='utf-8')
    md = [say('title', n=Path(art).name), '', say('warn'), '']
    name = lambda st: RANK[st][LANG == 'en']
    for u in sorted(units, key=lambda u: (order.index(u['status']), u['line'])):
        md, shown = md + [f"### {u['id']} ({say('line', n=u['line'])}) {u['text']}"], []
        for i in u['items']:
            md.append(f"- **{i['id']}** `{i['raw']}` {name(i['status'])}" + (f" ({i['hint']})" if i['hint'] else '') + (say('total', n=i['total']) if i['total'] > 3 else ''))
            for h in i['hits'][:1 if i['status'] in ('weak', 'same') else 2]:
                at = (h['doc'], h['page'], h['boxes'][0][1])
                old = any(x[:2] == at[:2] and abs(x[2] - at[2]) < 30 for x in shown)
                shown.append(at)
                md.append(f"  - {say('src', k=h['doc'] + 1 if len(docs) > 1 else '', p=h['page'])}: " + (say('again') if old else h['text']))
        md += [] if u['items'] else ['- ' + say('noclue')]
        md.append('')
    (out / 'sheet.md').write_text('\n'.join(md), encoding='utf-8')
    flat = [i['status'] for u in units for i in u['items']]
    print(', '.join([say('summary', n=len(units))] + [f'{name(s)} {flat.count(s)}' for s in order if s in flat] + [say('plainone', n=sum(not u['items'] for u in units))]), '→', out / 'sheet.md')


def load(out):
    global LANG
    data = json.loads((out / 'trace.json').read_text(encoding='utf-8'))
    LANG = data.get('lang', 'ko')
    return data


def find(out, phrase):
    data, ws, hits = load(out), list(dict.fromkeys(w.lower() for w in re.findall(r'[\w.%-]+', norm(phrase)))), []
    for k, d in enumerate(data['sources']):
        for p, page in enumerate(read_pdf(d['file'])):
            low = page['text'].lower()
            spots = sorted((m.start(), m.end(), n) for n, w in enumerate(ws) for m in re.finditer(r'(?<![a-z0-9])' + re.escape(w), low))
            for a, b, _ in spots:  # 여기서 시작하는 300자 안에 몇 낱말이 모였나
                near_ = [x for x in spots if a <= x[0] < a + 300]
                hits.append((-len({x[2] for x in near_}), max(x[1] for x in near_) - a, k, p, a, max(x[1] for x in near_), page))
    shown = []
    for n, _, k, p, a, b, page in sorted(hits, key=lambda h: h[:5]):
        if len(shown) == 5 or -n * 2 <= len(ws) > 1 or n == 0:
            break
        if any(x[:2] == (k, p) and abs(x[2] - a) < 300 for x in shown):
            continue
        shown.append((k, p, a))
        print(f"{say('src', k=k + 1 if len(data['sources']) > 1 else '', p=p + 1)} ({say('words', a=-n, b=len(ws))}): {context(page, a, b, 160)}\n")
    if not shown:
        print(say('notfound'))


# ---------- 보고서 ----------
LABEL = {'wrong': ('틀림', 'Wrong'), 'meaning': ('뜻이 다름', 'Changes the meaning'), 'unsupported': ('근거 없음', 'No support found'), 'outside': ('원문 밖', 'From elsewhere'), 'ok': ('맞음', 'Matches'), 'own': ('글쓴이의 말', "Writer's own words")}


def report(out):
    data, path = load(out), out / 'verdicts.json'
    label, units = {k: v[LANG == 'en'] for k, v in LABEL.items()}, data['units']
    try:
        ver = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    except ValueError as err:
        sys.exit(say('badjson', e=err))
    general = ver.pop('general', [])
    if not isinstance(general, list) or not all(isinstance(g, str) for g in general):
        sys.exit(say('badgeneral'))
    texts, rows, faults = {}, [], [say('unknown', u=k) for k in ver if k not in {u['id'] for u in units}]
    for u in units:
        v = ver.get(u['id'])
        if not v or v.get('verdict') not in LABEL:
            faults.append(say('noverdict', u=u['id']))
            continue
        if v['verdict'] in ('wrong', 'meaning', 'unsupported', 'outside') and not v.get('note'):
            faults.append(say('nonote', u=u['id']))
        show = None
        if v.get('evidence'):  # 근거 문장은 그 쪽에 글자 그대로 있어야 한다
            d, p = v.get('doc', 1) - 1, v.get('page', 0)
            texts.setdefault(d, None)
            texts[d] = texts[d] or read_pdf(data['sources'][d]['file'])
            page = texts[d][p - 1] if 0 < p <= len(texts[d]) else {'text': ''}
            at = next(spots(norm(v['evidence']), page['text'].lower()), None)
            if not at:
                faults.append(say('noevidence', u=u['id'], p=p))
            else:
                show = (d, p, boxes(page, at.start(), at.end()))
        elif u['items'] and v['verdict'] != 'own':
            hit = [i['hits'][0] for i in u['items'] if i['hits'] and i['status'] not in ('weak', 'apart')] or [i['hits'][0] for i in u['items'] if i['hits']]
            if hit:  # 이 문장의 실마리가 가장 많이 모인 쪽
                d, p = max([(h['doc'], h['page']) for h in hit], key=[(h['doc'], h['page']) for h in hit].count)
                y = [h for h in hit if (h['doc'], h['page']) == (d, p)][0]['boxes'][0][1]
                show = (d, p, [b for h in hit if (h['doc'], h['page']) == (d, p) for b in h['boxes'] if abs(b[1] - y) < 90])
        if v['verdict'] == 'ok' and not show:
            faults.append(say('needevidence', u=u['id']))
        rows.append((u, v, show))
    if faults:
        sys.exit('\n'.join([say('stopped')] + faults))
    order = list(LABEL)
    rows.sort(key=lambda r: (order.index(r[1]['verdict']), r[0]['line']))
    need = dict.fromkeys(r[2][:2] for r in rows if r[2])
    css = []
    with tempfile.TemporaryDirectory() as tmp:
        for d, p in need:
            subprocess.run(['pdftoppm', '-q', '-jpeg', '-r', '150', '-f', str(p), '-l', str(p), '-singlefile', data['sources'][d]['file'], f'{tmp}/p'], check=True)
            css.append(f".p{d}-{p}{{background-image:url(data:image/jpeg;base64,{base64.b64encode(Path(tmp, 'p.jpg').read_bytes()).decode()})}}")
    e, cards = html.escape, []
    for u, v, h in rows:
        line = e(u['text'])
        for i in u['items']:
            if i['status'] in ('missing', 'differs', 'apart') or v['verdict'] == 'ok' and i['kind'] == 'number':
                line = re.sub(rf"(?<![\w.]){re.escape(e(i['raw']))}(?![\d])", lambda m: f'<mark>{m[0]}</mark>', line, count=1)
        pic = f'<p class="none">{say("nospot")}</p>' if v['verdict'] != 'own' else ''
        if h:
            d, p, bs = h
            W, H, x0, x1 = data['sources'][d]['sizes'][p - 1]
            x0, x1 = min([x0] + [b[0] - 6 for b in bs]), max([x1] + [b[2] + 6 for b in bs])
            wide = x1 - x0
            top = max(0, min(b[1] for b in bs) - 50)
            tall = min(H - top, max(b[3] for b in bs) - top + 50)
            marks = ''.join(f'<i style="left:{(b[0] - x0) / wide * 100:.2f}%;top:{(b[1] - top) / tall * 100:.2f}%;width:{(b[2] - b[0]) / wide * 100:.2f}%;height:{(b[3] - b[1]) / tall * 100:.2f}%"></i>' for b in bs)
            pic = f'<figure><div class="crop p{d}-{p}" role="img" aria-label="{say("src", k="", p=p)}" style="aspect-ratio:{wide:.0f}/{tall:.0f};background-size:{W / wide * 100:.2f}% auto;background-position:{x0 / max(W - wide, 1) * 100:.2f}% {top / max(H - tall, 1) * 100:.2f}%">{marks}</div><figcaption>{e(Path(data["sources"][d]["file"]).name)}, {say("src", k="", p=p)}</figcaption></figure>'
        cards.append(f'<article class="{v["verdict"]}" id="{u["id"]}"><div class="say"><p class="v">{label[v["verdict"]]}</p><p>{line}</p>' + (f'<p class="note">{e(v["note"])}</p>' if v.get('note') else '') + (f'<p class="fix">{say("fix")}{e(v["fix"])}</p>' if v.get('fix') else '') + f'<p class="at">{say("line", n=u["line"])}</p></div>{pic}</article>')
    count = {k: sum(v['verdict'] == k for _, v, _ in rows) for k in LABEL}
    bar = ''.join(f'<label><input type="checkbox" data-k="{k}"{"" if k == "own" else " checked"}> {label[k]} {count[k]}</label>' for k in LABEL if count[k])
    whole = f'<section><h2>{say("general")}</h2><ul>{"".join(f"<li>{e(g)}</li>" for g in general)}</ul></section>' if general else ''
    title = e(say('head', n=Path(data['article']).name))
    page = f'''<!doctype html><html lang="{LANG}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#fff;color:#16181d;font:17px/1.65 system-ui,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;word-break:keep-all;overflow-wrap:anywhere}}header,main{{max-width:1180px;margin:auto;padding:24px 20px}}h1{{font-size:26px;line-height:1.3;margin:0 0 6px}}header p{{margin:0 0 14px;max-width:62ch}}h2{{font-size:19px;margin:18px 0 4px}}ul{{margin:0 0 14px;padding-left:22px;max-width:70ch}}label{{display:inline-flex;align-items:center;gap:6px;min-height:44px;margin-right:18px}}input{{width:19px;height:19px;accent-color:#16181d}}
article{{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:28px;padding:26px 0;border-top:1px solid #c9ccd3}}article[hidden]{{display:none}}.say p{{margin:0 0 10px}}.v{{font-weight:700;font-size:20px}}.wrong .v,.meaning .v{{color:#b3161b}}.unsupported .v{{color:#8a4b00}}.ok .v{{color:#14663a}}.outside .v,.own .v{{color:#4a5060}}.fix{{font-weight:600}}.at,figcaption,.none{{color:#565c69;font-size:15px}}mark{{background:#ffe45c;color:inherit;padding:0 2px}}
figure{{margin:0}}.crop{{position:relative;width:100%;background-size:100% auto;background-repeat:no-repeat;border:1px solid #c9ccd3}}.crop i{{position:absolute;background:#ffe45c;mix-blend-mode:multiply;outline:2px solid #d9a800}}@media(max-width:760px){{article{{grid-template-columns:1fr;gap:12px}}}}@media print{{header label{{display:none}}article{{break-inside:avoid}}}}{"".join(css)}</style>
<header><h1>{title}</h1><p>{say("lead")}</p>{whole}{bar}</header><main>{"".join(cards)}</main>
<script>const go=()=>document.querySelectorAll('[data-k]').forEach(b=>document.querySelectorAll('article.'+b.dataset.k).forEach(a=>a.hidden=!b.checked));document.addEventListener('change',go);go()</script></html>'''
    (out / 'report.html').write_text(page, encoding='utf-8')
    print(', '.join(f'{label[k]} {n}' for k, n in count.items() if n), f'→ {out / "report.html"}')
    mine = [f"  {u['id']} {u['text']}" for u, v, _ in rows if v['verdict'] == 'own']
    if mine:
        print('\n'.join([say('mine')] + mine))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('scan'); s.add_argument('article'); s.add_argument('pdf', nargs='+'); s.add_argument('--out', default='trace'); s.add_argument('--lang', choices=['ko', 'en'])
    f = sub.add_parser('find'); f.add_argument('out'); f.add_argument('phrase')
    r = sub.add_parser('report'); r.add_argument('out')
    a = ap.parse_args()
    if a.cmd == 'scan':
        scan(a.article, a.pdf, Path(a.out), a.lang)
    elif a.cmd == 'find':
        find(Path(a.out), a.phrase)
    else:
        report(Path(a.out))
