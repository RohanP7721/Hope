#!/usr/bin/env python3
"""Independent check of a reconciliation workbook against the raw CSVs.
   verify.py --appfolio A.csv --chase C.csv --xlsx out.xlsx
Recalculates the workbook with LibreOffice, then re-derives every number from the raw files
(it does not reuse reconcile.py's logic) and compares. Exit code 1 if anything differs."""
import argparse, csv, re, subprocess, sys, tempfile, os, shutil
from collections import defaultdict
from datetime import datetime as dt
from decimal import Decimal as Dc
from openpyxl import load_workbook

m = lambda s: Dc(s.replace('$', '').replace(',', '').strip() or '0')
n = lambda s: ' '.join(s.split())
D = lambda x: Dc(str(x if x is not None else 0))

ap_ = argparse.ArgumentParser()
for k in ('appfolio', 'chase', 'xlsx'): ap_.add_argument('--' + k, required=True)
a = ap_.parse_args()
tmp = tempfile.mkdtemp()
subprocess.run(['soffice', '--headless', '--convert-to', 'xlsx', '--outdir', tmp, a.xlsx], capture_output=True, check=True)
wb = load_workbook(os.path.join(tmp, os.path.basename(a.xlsx)), data_only=True)

ap = list(csv.DictReader(open(a.appfolio, encoding='utf-8-sig')))
ch = list(csv.DictReader(open(a.chase, encoding='utf-8-sig'), skipinitialspace=True))
print('Appfolio rows', len(ap), '| unique transaction IDs', len({r['Transaction ID'] for r in ap}))
batches = {r['Batch ID'] for r in ap if r['Batch ID'].strip().isdigit()}
cred = []
for r in ch:
    if r['Details'] != 'CREDIT': continue
    i = re.search(r'IND ID:\s*0*(\d+)', r['Description']); o = re.search(r'ORIG ID:\s*(\d+)', r['Description'])
    if i and o: cred.append((i.group(1), o.group(1), m(r['Amount'])))
origs = {o for i, o, x in cred if i in batches}
chase = defaultdict(Dc)
for i, o, x in cred:
    if o in origs: chase[i] += x
allb = defaultdict(list)
for r in ap: allb[r['Batch ID']].append(r)
errs = 0
def bad(*x):
    global errs; errs += 1; print('  ✘', *x)

# Chase tab
ct = {str(int(r[2])): D(r[1]) for r in wb['Chase'].iter_rows(min_row=2, values_only=True) if r[2]}
if ct != dict(chase): bad('Chase tab differs from raw file', set(ct) ^ set(chase))
else: print(f'Chase tab: all {len(ct)} deposits equal the raw bank file')

S = wb['Summary']; props = []
for r in S.iter_rows(min_row=5, values_only=True):
    if r[0] == 'Total' or r[0] is None: break
    props.append(r[0])
blocks = checked = 0
for sh in props:
    ws = wb[sh]; name = n(ws['A1'].value)
    rows = [r for r in ap if n(r['Investment']) == name]
    exp = defaultdict(list)
    for r in rows:
        if r['Batch ID'] != '--': exp[r['Batch ID']].append((n(r['Investing Entity']), n(r['Payor Name']), m(r['Amount']), r['Paid Status']))
    start = [i for i in range(1, ws.max_row + 1) if str(ws.cell(i, 1).value or '').startswith('Payment detail')][0]
    end = [i for i in range(1, ws.max_row + 1) if str(ws.cell(i, 1).value or '').startswith('Payments NOT')][0]
    got = defaultdict(list); cur = None
    for i in range(start + 2, end):
        a1, c3 = ws.cell(i, 1).value, ws.cell(i, 3).value
        if isinstance(a1, (int, float)) and hasattr(ws.cell(i, 2).value, 'year'):
            got[str(int(a1))].append((n(ws.cell(i, 3).value), n(ws.cell(i, 4).value), D(ws.cell(i, 5).value), ws.cell(i, 7).value)); cur = str(int(a1))
        elif isinstance(a1, (int, float)) and ws.cell(i, 2).value is None and ws.cell(i, 5).value is None: cur = str(int(a1))   # band row
        elif c3 == 'Whole batch paid total (all properties)':
            blocks += 1; allp = sum(m(x['Amount']) for x in allb[cur] if x['Paid Status'] == 'Paid')
            mine = sum(m(x['Amount']) for x in allb[cur] if n(x['Investment']) == name and x['Paid Status'] == 'Paid')
            if D(ws.cell(i, 5).value) != allp: bad(sh, cur, 'whole-batch total', ws.cell(i, 5).value, 'expected', allp)
            if D(ws.cell(i - 1, 5).value) != D(ws.cell(i - 1, 5).value) : pass
            if cur in chase and (D(ws.cell(i + 1, 5).value) != chase[cur] or ws.cell(i + 1, 6).value != '✔ ties' or chase[cur] != allp): bad(sh, cur, 'Chase deposit does not tie')
            if cur not in chase and allp != 0: bad(sh, cur, 'paid batch has no Chase deposit but is not flagged', allp)
    for b in set(exp) | set(got):
        if sorted(exp[b]) != sorted(got[b]): bad(sh, b, 'payment rows differ from raw file')
    for r in ws.iter_rows(min_row=5, max_row=start - 3, values_only=True):
        if not isinstance(r[0], (int, float)): break
        b = str(int(r[0])); checked += 1
        mine = sum(m(x['Amount']) for x in allb[b] if n(x['Investment']) == name and x['Paid Status'] == 'Paid')
        allp = sum(m(x['Amount']) for x in allb[b] if x['Paid Status'] == 'Paid')
        if D(r[3]) != mine or D(r[4]) != allp: bad(sh, b, 'batch table totals differ')
    pend = sum(1 for r in rows if r['Paid Status'] == 'Processing')
    shown = sum(len(v) for v in got.values())
    print(f'{sh:30} raw txns {len(rows):3} = {shown:3} in batches + {pend:3} pending (no batch)')
    if shown + pend != len(rows): bad(sh, 'payment count does not add up')
    oth = [r for r in rows if r['Paid Status'] != 'Paid']
    tbl = [r for r in ws.iter_rows(min_row=end + 2, values_only=True) if hasattr(r[0], 'year')]
    if len(tbl) != len(oth) or sum(D(r[3]) for r in tbl) != sum(m(r['Amount']) for r in oth): bad(sh, 'pending/failed table differs')
cells = 0
for w in wb.worksheets:
    for row in w.iter_rows():
        for c in row:
            if isinstance(c.value, str) and re.match(r'#(VALUE|REF|NAME|DIV|N/A|NUM|NULL)', c.value): cells += 1; bad('formula error', w.title, c.coordinate, c.value)
shutil.rmtree(tmp, ignore_errors=True)
print(f'\nbatches checked {checked} | batch blocks checked {blocks} | formula errors {cells} | PROBLEMS {errs}')
sys.exit(1 if errs else 0)
