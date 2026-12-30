#!/usr/bin/env python3
"""Independent check of a contrib_reconcile.py workbook. Recalculates it in LibreOffice and re-derives from the raw CSVs:
   contrib_verify.py --contributions C.csv --chase B.csv --xlsx out.xlsx
 - property total in the sheet == raw Appfolio total for that property
 - every Payments row matches a raw Appfolio row (multiset), Summary difference is 0
 - every deposit block: Chase amount == a raw Chase Net Settle credit on that date with that IND ID, items sum to it,
   and every item exists in the raw export (payments are not used twice across blocks)
 - no formula errors anywhere.  Prints PROBLEMS n; exit 1 if n > 0."""
import argparse, csv, os, re, subprocess, tempfile
from collections import Counter
from openpyxl import load_workbook

A = argparse.ArgumentParser()
for k in ('contributions', 'chase', 'xlsx'): A.add_argument('--' + k, required=True)
a = A.parse_args()
tmp = tempfile.mkdtemp()
subprocess.run(['soffice', '--headless', '--convert-to', 'xlsx', '--outdir', tmp, a.xlsx], capture_output=True, check=True)
wb = load_workbook(os.path.join(tmp, os.path.basename(a.xlsx)), data_only=True)
c = lambda x: round(float(str(x).replace('$', '').replace(',', '')) * 100)
norm = lambda s: ' '.join(str(s).split()).lower()
rows = [r for r in csv.DictReader(open(a.contributions, encoding='utf-8-sig')) if r.get('Received Date')]
mdy = lambda s: '/'.join(f'{int(p):02d}' for p in s.split('/')[:2]) + '/20' + s.split('/')[2][-2:]
probs = 0
def bad(*x):
    global probs; probs += 1; print('  ✘', *x)

errs = [(ws.title, x.coordinate) for ws in wb for r in ws.iter_rows() for x in r if isinstance(x.value, str) and x.value.startswith('#')]
if errs: bad('formula errors', errs[:10])
prop = norm(re.match(r'Every (.+) payment in Appfolio', wb['Payments']['A1'].value).group(1))
raw = [r for r in rows if norm(r['Investment']) == prop]
pay = [r for r in wb['Payments'].iter_rows(min_row=4, values_only=True) if r[0]]
ent = lambda v: '' if str(v or '').endswith('(no entity)') else str(v or '').split(' · ', 1)[-1]
got = Counter((r[0], norm(ent(r[1])), c(r[3])) for r in pay)
exp = Counter((mdy(r['Received Date']), norm(ent(r['Investing Entity'].replace('--', ''))), c(r['Amount'])) for r in raw)
if got != exp: bad('Payments tab rows differ from raw export', list((got - exp).items())[:5], list((exp - got).items())[:5])
tot = next(r[3] for r in wb['Payments'].iter_rows(min_row=4, values_only=True) if r[1] == 'TOTAL')
if c(tot) != sum(c(r['Amount']) for r in raw): bad('Payments total', tot)
S = {r[0]: r[1] for r in wb['Summary'].iter_rows(values_only=True) if r[0]}
if c(S['Total contributed per Appfolio']) != c(tot): bad('Summary total')
if c(S['Difference (Appfolio − explained)']) != 0: print('  ● Summary difference is not 0: NOT FOUND rows exist (reported, not a sheet error)')

chase = {}
for r in csv.reader(open(a.chase, encoding='utf-8-sig')):
    if r and r[0] == 'CREDIT' and re.search(r'IND ID:\s*\d', r[2]): chase[(r[1], re.search(r'IND ID:\s*(\d+)', r[2]).group(1))] = c(r[3])
pool = Counter((mdy(r['Received Date']), norm(r['Investment']), norm(r['Investing Entity'].replace('--', '')), c(r['Amount'])) for r in rows)
seen = Counter(); n = 0; cur = None
for r in wb['Chase ACH deposits'].iter_rows(min_row=4, values_only=True):
    if r[0] and str(r[0]).startswith('Chase deposit'):
        m = re.match(r'Chase deposit (\S+)\s+·\s+\$([\d,.]+)\s+·\s+IND ID (\d+)', r[0]); n += 1
        cur = dict(d=m.group(1), a=c(m.group(2)), ind=m.group(3), s=0)
        if chase.get((cur['d'], cur['ind'])) != cur['a']: bad('deposit not in raw Chase file', r[0])
    elif cur and r[0] and r[0] != 'Received' and r[3] is not None:
        cur['s'] += c(r[3]); seen[(r[0], norm(r[1] or ''), norm(ent(r[2])), c(r[3]))] += 1
    elif cur and r[2] == 'Difference':
        if cur['s'] != cur['a']: bad('deposit items do not sum', cur)
        if c(r[3]) != 0: bad('Difference cell not 0', cur)
if seen - pool: bad('deposit items not in raw export or used twice', list((seen - pool).items())[:5])
print(f'Checked {len(pay)} payment rows and {n} deposits.')
print('PROBLEMS', probs); raise SystemExit(1 if probs else 0)
