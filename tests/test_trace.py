"""python3 -m unittest discover tests    (needs poppler)"""
import json, re, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / 'skills/source-trace/scripts/trace.py'
PAPER, KOREAN = ROOT / 'examples/paper.pdf', ROOT / 'tests/korean.pdf'


def run(*a):
    return subprocess.run([sys.executable, '-B', str(TOOL), *map(str, a)], capture_output=True, text=True, encoding='utf-8')


class Trace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def scan(self, text, *pdf, lang=None):
        art = self.dir / 'a.md'
        art.write_text(text, encoding='utf-8')
        out = self.dir / 'out'
        got = run('scan', art, *pdf, '--out', out, *(['--lang', lang] if lang else []))
        self.assertEqual(got.returncode, 0, got.stderr)
        self.units = json.loads((out / 'trace.json').read_text(encoding='utf-8'))['units']
        return {i['raw']: i for u in self.units for i in u['items']}

    def judge(self, ver):
        (self.dir / 'out/verdicts.json').write_text(json.dumps(ver), encoding='utf-8')
        return run('report', self.dir / 'out')

    def test_two_columns_numbers(self):
        c = self.scan('The gap was 1.6 points (d = 0.38). In all 178 pupils finished and 92% agreed.', PAPER)
        self.assertEqual([c[k]['status'] for k in ('1.6', '0.38', '178', '92%')], ['same', 'same', 'missing', 'same'])
        self.assertIn('187', c['178']['hint'])

    def test_percent_is_not_a_bare_number(self):
        self.assertEqual(self.scan('The share was 46% of pupils.', PAPER)['46%']['status'], 'apart')

    def test_quotes(self):
        good, bad = 'an unanswered question keeps a place open for the explanation', 'an unanswered question keeps a door open for the next explanation'
        c = self.scan(f'They write "{good}". They also write "{bad}".', PAPER)
        self.assertEqual((c[good]['status'], c[bad]['status']), ('same', 'differs'))

    def test_korean_source(self):
        q = '이 결과만으로 공책이 탐구를 늘렸다고 말할 수는 없다'  # 원문에서 줄 끝에 걸려 낱말이 끊긴다
        c = self.scan(f'초등학생 32,000명 가운데 27.4%가 쓴다. 1억 5천만 원이 들었다. 2만 3천 명이 답했다. 보고서는 "{q}"고 했다.', KOREAN)
        self.assertEqual([c[k]['status'] for k in ('32,000', '27.4%', '1억 5천만', '2만 3천', q)], ['same', 'same', 'same', 'missing', 'same'])

    def test_several_sources(self):
        c = self.scan('학생 32,000명과 다른 논문의 214명을 견주었다.', KOREAN, PAPER)
        self.assertEqual((c['32,000']['hits'][0]['doc'], c['214']['hits'][0]['doc']), (0, 1))
        got = self.judge({'s01': {'verdict': 'ok', 'doc': 2, 'page': 1, 'evidence': '214 pupils took part'}})
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn('paper.pdf', (self.dir / 'out/report.html').read_text(encoding='utf-8'))

    def test_language_follows_the_article(self):
        self.scan('There were 214 pupils.', PAPER)
        sheet = (self.dir / 'out/sheet.md').read_text(encoding='utf-8')
        self.assertIsNone(re.search('[가-힣]', sheet))
        self.judge({'s01': {'verdict': 'ok'}})
        self.assertIsNone(re.search('[가-힣]', (self.dir / 'out/report.html').read_text(encoding='utf-8')))
        self.scan('There were 214 pupils.', PAPER, lang='ko')
        self.assertIn('원문에 있음', (self.dir / 'out/sheet.md').read_text(encoding='utf-8'))

    def test_report_refuses_bad_evidence(self):
        self.scan('There were 214 pupils. I liked it.', PAPER)
        for ver, why in [({'s01': {'verdict': 'ok'}}, 's02: no verdict'),
                         ({'s01': {'verdict': 'ok', 'page': 1, 'evidence': 'pupils were 214 years old'}, 's02': {'verdict': 'own'}}, 'word for word'),
                         ({'s01': {'verdict': 'ok', 'page': 9, 'evidence': '214 pupils'}, 's02': {'verdict': 'own'}}, 'word for word'),
                         ({'s01': {'verdict': 'wrong'}, 's02': {'verdict': 'own'}}, 'reason'),
                         ({'s01': {'verdict': 'ok'}, 's02': {'verdict': 'own'}, 's09': {'verdict': 'own'}}, 's09')]:
            got = self.judge(ver)
            self.assertNotEqual(got.returncode, 0)
            self.assertIn(why, got.stderr)
            self.assertFalse((self.dir / 'out/report.html').exists())

    def test_article_text_cannot_inject_html(self):
        self.scan('There were 214 <b onclick=x>pupils</b> & "so on" a < b.', PAPER)
        self.judge({'s01': {'verdict': 'wrong', 'note': '<script>alert(1)</script>'}})
        self.assertNotIn('<script>alert', (self.dir / 'out/report.html').read_text(encoding='utf-8'))

    def test_hint_shows_numbers_at_the_spot(self):
        c = self.scan('They scored 14.2 and 12.6, a difference of 1.6 points (d = 0.58).', PAPER)
        self.assertIn('0.38', c['0.58']['hint'])

    def test_general_notes_come_first(self):
        self.scan('There were 214 pupils.', PAPER)
        self.judge({'s01': {'verdict': 'ok'}, 'general': ['No <random> assignment.']})
        page = (self.dir / 'out/report.html').read_text(encoding='utf-8')
        self.assertLess(page.index('No &lt;random&gt; assignment.'), page.index('<article'))
        self.assertIn('must be a list', self.judge({'s01': {'verdict': 'ok'}, 'general': 'x'}).stderr)

    def test_find(self):
        self.scan('There were 214 pupils.', PAPER)
        got = run('find', self.dir / 'out', 'not randomly assigned')
        self.assertIn('p. 1 (3/3 words)', got.stdout)
        self.assertIn('do not occur', run('find', self.dir / 'out', 'zebra').stdout)
        self.assertIn('do not occur', run('find', self.dir / 'out', 'zebra keep giraffe order').stdout)

    def test_broken_pdf(self):
        bad = self.dir / 'bad.pdf'
        bad.write_text('<html>404</html>')
        (self.dir / 'a.md').write_text('There were 214 pupils.')
        got = run('scan', self.dir / 'a.md', bad, '--out', self.dir / 'x')
        self.assertIn('cannot read this PDF', got.stderr)

    def test_examples(self):
        planted = json.loads((ROOT / 'tests/planted.json').read_text(encoding='utf-8'))
        text = (ROOT / 'examples/summary.md').read_text(encoding='utf-8')
        for p in planted:
            self.assertEqual(text.count(p['text']), 1, p['text'])


if __name__ == '__main__':
    unittest.main()
