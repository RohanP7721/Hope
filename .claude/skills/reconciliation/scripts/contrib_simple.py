#!/usr/bin/env python3
"""Simple per-investor view: committed vs paid, did the money reach Chase, still owed, overpaid.
   contrib_reconcile.py ... --property "<A>" --investors invA.csv --json A.json      (once per property)
   contrib_simple.py --out out.xlsx A.json B.json
One Overview tab, then per property: Investors (one row each) and Payments (every Appfolio row, where it is in Chase)."""
import argparse, json
from collections import defaultdict
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

A = argparse.ArgumentParser(); A.add_argument('--out', required=True); A.add_argument('json', nargs='+'); a = A.parse_args()
norm = lambda s: ' '.join(s.split()).lower()
B = Font(bold=True); W = Font(bold=True, color='FFFFFF'); H = PatternFill('solid', fgColor='1F4E79'); M = '#,##0.00'
G = PatternFill('solid', fgColor='E2EFDA'); Y = PatternFill('solid', fgColor='FFF2CC'); R = PatternFill('solid', fgColor='F8CBAD')
CASH = {'ACH batch', 'Direct to Chase'}                       # money that should be in Chase
HOW = {'ACH batch': 'ACH (Appfolio)', 'Direct to Chase': 'Wire / direct to Chase', 'Internal transfer': 'Moved from another deal',
       'Sweat equity': 'Sweat equity', 'Reversal': 'Reversal', 'Refund': 'Refund', 'Zero row': '$0 row',
       'Likely ACH (unproven)': 'ACH (Appfolio)', 'NOT FOUND': 'ACH (Appfolio)'}

def hdr(ws, row, vals):
    for k, v in enumerate(vals, 1):
        x = ws.cell(row, k, v); x.font = W; x.fill = H; x.alignment = Alignment(wrap_text=True, vertical='top')

def label(name):   # short tab name: up to 3 words after "Jupiter", max 18 chars
    out = ''
    for w in name.replace('Jupiter ', '', 1).split():
        if len((out + ' ' + w).strip()) > 18: break
        out = (out + ' ' + w).strip()
    return out or name[:18]

wb = Workbook(); ov = wb.active; ov.title = 'Overview'
ov['A1'] = 'Investor reconciliation: committed vs paid vs Chase'; ov['A1'].font = Font(bold=True, size=14)
ov['A2'] = 'Only the properties below. Other properties in the same Chase deposits are ignored.'
hdr(ov, 4, ['Property', 'Committed $', 'Paid in Appfolio $', 'Reached Chase (ACH + wire) $', 'Credited without new cash $', 'Still to pay $', 'Paid over commitment $', 'Every ACH payment found in Chase?'])
for n, path in enumerate(a.json):
    d = json.load(open(path)); rows = d['rows']; L = label(d['property'])
    com = {norm(e): (e, amt, mc) for e, mc, amt, *_ in d['commitments']}; who = {norm(e): x[0] for e, *_, x in [(c[0], c[3:] or ['']) for c in d['commitments']]}
    inv = defaultdict(lambda: defaultdict(int)); name = {}; cls = {}; notes = defaultdict(list)
    for r in rows:
        k = norm(r['entity']); name[k] = r['entity']; cls[k] = r['cls']; c = r['cents']; t = inv[k]
        t['total'] += c
        if r['how'] in CASH or r['how'] in ('Likely ACH (unproven)', 'NOT FOUND'):
            t['ach' if r['how'] != 'Direct to Chase' else 'wire'] += c
            if r['how'] in CASH: t['chase'] += c
            if r['how'] == 'Direct to Chase': notes[k].append(f'Wire {r["cents"]/100:,.2f} on {r["chase_date"]}' + (f' ({r["note"].split(". ", 1)[1]})' if '. Sent by' in r['note'] else ''))
        else:
            t['nocash'] += c; notes[k].append(f'{HOW.get(r["how"], r["how"])} {c/100:,.2f}' + (f': {r["details"]}' if r['how'] == 'Internal transfer' else ''))
    for k, (e, c, v) in com.items():
        name.setdefault(k, e); cls.setdefault(k, v); inv[k]
    ws = wb.create_sheet(f'{L} – Investors'); ps = wb.create_sheet(f'{L} – Payments')
    ws['A1'] = d['property']; ws['A1'].font = Font(bold=True, size=14)
    hdr(ws, 3, ['Investor (investing entity)', 'Appfolio contact', 'Class', 'Committed $', 'Paid by ACH in Appfolio $', 'ACH found in Chase $', 'Wired direct to Chase $',
                'Credited without new cash $ (transfer / sweat)', 'Total paid $', 'Still to pay $', 'Paid over commitment $', 'Status', 'Note'])
    tot = defaultdict(int); rw = 4; allach = True
    for k in sorted(inv, key=lambda k: name[k].lower()):
        t = inv[k]; cm = round(com[k][1] * 100) if k in com else None
        assert t['ach'] + t['wire'] + t['nocash'] == t['total'], name[k]
        owed = max(cm - t['total'], 0) if cm is not None else None; over = max(t['total'] - cm, 0) if cm is not None else None
        missing = t['ach'] + t['wire'] - t['chase']; allach &= missing == 0
        st = (f'✘ {missing/100:,.2f} not found in Chase' if missing else '● No commitment on file' if cm is None
              else f'⚠ Still owes {owed/100:,.2f}' if owed else f'⚠ Overpaid {over/100:,.2f}' if over else '✔ Paid in full, in Chase')
        vals = [name[k], who.get(k, ''), cls[k], cm and cm / 100, t['ach'] / 100, t['chase'] / 100 - t['wire'] / 100, t['wire'] / 100, t['nocash'] / 100, t['total'] / 100,
                owed is not None and owed / 100, over is not None and over / 100, st, '; '.join(notes[k])]
        if cm is None: vals[9] = vals[10] = None
        for j, v in enumerate(vals, 1): ws.cell(rw, j, v).number_format = M
        ws.cell(rw, 12).fill = R if st[0] == '✘' else Y if st[0] in '⚠●' else G
        for key, v in [('cm', cm or 0), ('ach', t['ach']), ('chase', t['chase']), ('wire', t['wire']), ('nocash', t['nocash']), ('total', t['total']), ('owed', owed or 0), ('over', over or 0)]: tot[key] += v
        rw += 1
    assert tot['total'] == sum(r['cents'] for r in rows)
    for j, v in enumerate(['TOTAL', '', '', tot['cm'] / 100, tot['ach'] / 100, (tot['chase'] - tot['wire']) / 100, tot['wire'] / 100, tot['nocash'] / 100, tot['total'] / 100, tot['owed'] / 100, tot['over'] / 100], 1):
        x = ws.cell(rw, j, v); x.font = B; x.number_format = M
    ws.cell(rw + 2, 1, '✔ = paid what they committed and every dollar is in Chase.  ⚠ = still owes, or paid more than committed.  ✘ = Appfolio shows a payment that is not in Chase.')
    ws.cell(rw + 3, 1, 'ACH is matched to the Chase "Net Settle" deposit it landed in (the deposit also carries other properties\' money). Wires are matched by the TRN number in Appfolio.')
    for col, w in zip('ABCDEFGHIJKLM', [36, 22, 8, 13, 15, 14, 13, 17, 13, 12, 13, 24, 70]): ws.column_dimensions[col].width = w
    ws.freeze_panes = 'C4'

    hdr(ps, 1, ['Received', 'Investor', 'Amount $', 'How paid', 'In Chase?', 'Chase date', 'Chase deposit total $ (may include other properties)', 'Note'])
    for i, r in enumerate(rows, 2):
        inb = '✔ Yes' if r['how'] in CASH else '✘ No' if r['how'] in ('NOT FOUND', 'Likely ACH (unproven)') else '— No bank movement'
        note = r['note'] if r['how'] in ('Direct to Chase', 'NOT FOUND', 'Likely ACH (unproven)') else r['details'] if r['how'] not in CASH else ''
        for j, v in enumerate([r['date'], r['entity'], r['cents'] / 100, HOW.get(r['how'], r['how']), inb, r['chase_date'], r['chase_amount'], note], 1): ps.cell(i, j, v)
        for j in (3, 7): ps.cell(i, j).number_format = M
        ps.cell(i, 5).fill = G if inb[0] == '✔' else R if inb[0] == '✘' else Y
    for col, w in zip('ABCDEFGH', [11, 36, 13, 22, 18, 11, 20, 60]): ps.column_dimensions[col].width = w
    ps.freeze_panes = 'A2'

    for j, v in enumerate([d['property'], tot['cm'] / 100, tot['total'] / 100, tot['chase'] / 100, tot['nocash'] / 100, tot['owed'] / 100, tot['over'] / 100, '✔ Yes' if allach else '✘ No'], 1):
        ov.cell(5 + n, j, v).number_format = M
    ov.cell(5 + n, 8).fill = G if allach else R
for col, w in zip('ABCDEFGH', [50, 14, 15, 17, 17, 13, 15, 18]): ov.column_dimensions[col].width = w
wb.save(a.out); print('Saved', a.out)
