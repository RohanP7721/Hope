#!/usr/bin/env python3
"""Full reconciliation of ONE property from the Appfolio *Contributions* export (no Batch IDs) against Chase.
   contrib_reconcile.py --contributions C.csv --chase B.csv --property "Jupiter 7 Unit DG Portfolio"
                        [--investors Prospective_Investors.csv] [--bank-keywords "SEVEN|WEBSTER"] [--out out.xlsx]
Without --out it prints the analysis only. Every Appfolio row of the property is accounted for:
  ACH payment     -> a Chase Regions "Net Settle" deposit, matched by amount + date across ALL properties
  TRN in details  -> the Chase line carrying that TRN (wires, RTP, online transfers)
  Sweat equity    -> no cash by design;  internal transfer between deals -> no new cash
  Refund (< 0)    -> Chase debits found by TRN / payee name
Asserts every matched deposit ties out to the cent and the categories add up to the Appfolio total."""
import argparse, csv, re, sys
from datetime import datetime as D, timedelta as T
from collections import defaultdict
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

A = argparse.ArgumentParser()
A.add_argument('--contributions', required=True); A.add_argument('--chase', required=True); A.add_argument('--property', required=True)
A.add_argument('--investors'); A.add_argument('--names'); A.add_argument('--bank-keywords'); A.add_argument('--out')
a = A.parse_args()
norm = lambda s: ' '.join(s.split()).lower()
cents = lambda s: round(float(s.replace('$', '').replace(',', '').strip() or 0) * 100)
fd = lambda d: f'{d:%m/%d/%Y}'

rows = [r for r in csv.DictReader(open(a.contributions, encoding='utf-8-sig')) if r.get('Received Date')]
need = {'Received Date', 'Investment', 'Investing Entity', 'Membership Class', 'Payment Details', 'Amount'}
if need - set(rows[0]): sys.exit(f'Contributions file is missing columns: {sorted(need - set(rows[0]))}')
for r in rows: r['_d'] = D.strptime(r['Received Date'], '%m/%d/%y').date(); r['_a'] = cents(r['Amount'])
P = norm(a.property)
dgi = [i for i, r in enumerate(rows) if norm(r['Investment']) == P]
if not dgi:
    near = sorted({r['Investment'] for r in rows if set(P.split()) & set(norm(r['Investment']).split())})[:8]
    sys.exit(f'No rows for "{a.property}". Close names: {near}')
PNAME = rows[dgi[0]]['Investment']
chase = [r for r in csv.reader(open(a.chase, encoding='utf-8-sig')) if r and r[0] in ('CREDIT', 'DEBIT')]
for r in chase: r += [D.strptime(r[1], '%m/%d/%Y').date(), round(float(r[3]) * 100)]   # r[-2] date, r[-1] cents

# ---------- 1. ACH payments (all properties) -> Chase batch deposits
ach = [dict(i=i, d=r['_d'], a=r['_a']) for i, r in enumerate(rows) if r['Payment Details'].strip() == 'ACH payment' and r['_a'] > 0]
def trn(desc):
    m = re.search(r'(?:TRN|TRANSACTION#)\s*:?\s*(\d\w{6,})', desc, re.I); return m.group(1) if m else ''
deps = sorted([dict(d=r[-2], a=r[-1], trn=trn(r[2]), ind=re.search(r'IND ID:\s*(\d+)', r[2]).group(1)) for r in chase
               if r[0] == 'CREDIT' and 'Net Settle' in r[2] and 'IND ID' in r[2]], key=lambda x: x['d'])
used, done = {}, {}   # used: payment index -> deposit index

def window(k, lo, hi, pool):
    d = deps[k]['d']; return sorted([x for x in pool if d - T(days=lo) <= x['d'] <= d - T(days=hi)], key=lambda x: (x['d'], x['i']))

def subset(items, target, cap=400000):
    best = {0: ()}   # oldest items first, so the first exact hit prefers older payments
    for k, it in enumerate(items):
        new = {s + it['a']: c + (k,) for s, c in best.items() if s + it['a'] <= target and s + it['a'] not in best}
        best.update(new)
        if target in best: return [items[j] for j in best[target]]
        if len(best) > cap: return None
    return None

def whole_days(items, target):
    byd = defaultdict(list)
    for x in items: byd[x['d']].append(x)
    days = sorted(byd)
    for s0 in range(len(days)):
        s = 0
        for e in range(s0, len(days)):
            s += sum(x['a'] for x in byd[days[e]])
            if s == target: return [x for d in days[s0:e + 1] for x in byd[d]]
            if s > target: break
    return None

def take(k, hit, how):
    done[k] = (how, hit)
    for x in hit: used[x['i']] = k

free = lambda: [x for x in ach if x['i'] not in used]
for k in range(len(deps)):                       # pass 1: runs of whole days (strongest evidence)
    hit = whole_days(window(k, 14, 1, free()), deps[k]['a'])
    if hit: take(k, hit, 'whole days')
for k in range(len(deps)):                       # pass 2: any subset in a tight lag window
    if k not in done:
        hit = subset(window(k, 9, 2, free()), deps[k]['a'])
        if hit: take(k, hit, 'amount + date')
for k in range(len(deps)):                       # pass 3: borrow an identical-amount payment from another deposit if a free twin can take its place there
    if k in done: continue
    fr = free(); swap = {}
    for x in window(k, 9, 1, [y for y in ach if y['i'] in used]):
        o = deps[used[x['i']]]['d']
        tw = [y for y in fr if y['a'] == x['a'] and o - T(days=14) <= y['d'] < o and y['i'] not in swap.values()]
        if tw: swap[x['i']] = tw[0]['i']
    pool = window(k, 9, 1, fr) + [x for x in ach if x['i'] in swap]
    hit = subset(sorted(pool, key=lambda x: (x['d'], x['i'])), deps[k]['a'])
    if not hit: continue
    for x in hit:
        if x['i'] in swap:
            ok = used[x['i']]; h, its = done[ok]
            done[ok] = (h if h != 'whole days' else 'amount + date', [y for y in its if y['i'] != x['i']] + [next(y for y in ach if y['i'] == swap[x['i']])])
            used[swap[x['i']]] = ok; del used[x['i']]
    take(k, hit, 'amount + date')
for k, (h, its) in done.items(): assert sum(x['a'] for x in its) == deps[k]['a'], deps[k]

# ---------- 2. classify every row of the property
def chase_by_key(key): return [r for r in chase if key in r[2].replace(' ', '')] if key else []
def classify(i):
    r = rows[i]; pd = r['Payment Details'].strip(); t = re.search(r'(?:TRN|TRANSACTION#|Transaction number)\s*:?\s*(\d\w{6,})', pd, re.I)
    if r['_a'] == 0: return 'Zero row', '', None, '$0.00 row, no money involved.'
    if 'sweat' in pd.lower(): return 'Sweat equity', '', None, 'Non-cash credit. Nothing in the bank by design.'
    if r['_a'] < 0:
        lines = sorted({tuple(x[:4]) for x in chase_by_key(t and t.group(1)) + chase_by_key(re.sub(r'\W', '', r['Investing Entity']))}, key=lambda x: D.strptime(x[1], '%m/%d/%Y'))
        if 'refund' in pd.lower():
            return 'Refund', '', None, 'Chase lines: ' + ('; '.join(f'{x[1]} {x[0]} {float(x[3]):,.2f}' for x in lines) or 'none found, check manually')
        return 'Internal transfer', '', None, 'Moved to another deal in Appfolio. No new cash.'
    if 'transfer' in pd.lower() and not t: return 'Internal transfer', '', None, 'Moved from another deal in Appfolio. No new cash.'
    if t:
        hit = [x for x in chase if t.group(1) in x[2] and x[0] == 'CREDIT']
        if len(hit) != 1: return 'NOT FOUND', '', None, f'TRN {t.group(1)} matches {len(hit)} Chase credits'
        x = hit[0]; note = 'Found by TRN'
        if x[-1] != r['_a']:
            acct = re.search(r'CHK \.\.\.(\d+)', x[2])
            back = [y for y in chase if acct and y[0] == 'DEBIT' and f'...{acct.group(1)}' in y[2] and y[-2] > x[-2]] if acct else []
            note = f'Chase got {x[-1]/100:,.2f} vs Appfolio {r["_a"]/100:,.2f}.' + (' Later sent back to same account: ' + '; '.join(f'{y[1]} {float(y[3]):,.2f}' for y in back) if back else '')
        return 'Direct to Chase', fd(x[-2]), x[-1] / 100, note
    if i in used:
        k = used[i]; return 'ACH batch', fd(deps[k]['d']), deps[k]['a'] / 100, '' if done[k][0] == 'whole days' else 'Matched by amount + date; other investors may have paid the same amount'
    return 'NOT FOUND', '', None, 'No Chase deposit fits. Check Appfolio (failed / reversed?) or a later Chase file.'

cl = {i: classify(i) for i in dgi}
# investor name: Prospective Investors (by entity / company), else a single-deal export with a Prospect column (by date + amount)
def person(contact): return ' '.join(reversed([x.strip() for x in contact.split(',', 1)]))
names, by_row, due = {}, {}, {}
if a.investors:
    for r in csv.DictReader(open(a.investors, encoding='utf-8-sig')):
        for k in (r.get('Investing Entity'), r.get('Company Name')):
            if k and k != '--': names[norm(k)] = person(r['Contact'])
if a.names:
    for r in csv.DictReader(open(a.names, encoding='utf-8-sig')):
        by_row[(D.strptime(r['Date Received'], '%m/%d/%y').date(), round(float(r['Amount'].replace('$', '').replace(',', '')) * 100))] = r['Prospect']
        if r.get('Expect Funds By Date', '--') not in ('', '--'): due[list(by_row)[-1]] = D.strptime(r['Expect Funds By Date'], '%m/%d/%y').date()
last_bank = max(r[-2] for r in chase)
for i in dgi:   # an ACH still inside its Appfolio window is pending, not missing
    e = due.get((rows[i]['_d'], rows[i]['_a']))
    if cl[i][0] == 'NOT FOUND' and e and e > last_bank:
        cl[i] = ('ACH pending', '', None, f'Processing. Not yet in Chase. Expected by {fd(e)}.')
def who(i):
    r = rows[i]; e = r['Investing Entity']
    n = names.get(norm(e)) or by_row.get((r['_d'], r['_a']), '')
    return f'{n or "(name not in files)"} · {e if e not in ("", "--") else "(no entity)"}'
def ref(i):  # batch ID / transaction number that proves this row
    how = cl[i][0]
    if i in used: d = deps[used[i]]; return f'Batch ID {d["ind"]} · TRN {d["trn"]}'
    if how == 'Refund':
        t = re.search(r'TRN:\s*(\d\w+)', rows[i]['Payment Details'])
        hits = chase_by_key(t and t.group(1)) + chase_by_key(re.sub(r'\W', '', rows[i]['Investing Entity']))
        return ', '.join(sorted({'TRN ' + trn(x[2]) for x in hits if trn(x[2])}))
    n = trn(rows[i]['Payment Details'])
    return f'TRN {n}' if n else ''
cat = defaultdict(int)
for i in dgi: cat[cl[i][0]] += rows[i]['_a']
total = sum(rows[i]['_a'] for i in dgi); assert sum(cat.values()) == total
missing = [i for i in dgi if cl[i][0] == 'NOT FOUND']
com = {}
if a.investors:
    for r in csv.DictReader(open(a.investors, encoding='utf-8-sig')):
        if r.get('Firm Committed', '--') not in ('', '--'):
            for k in (r['Investing Entity'], ' '.join(reversed([x.strip() for x in r['Contact'].split(',', 1)]))):
                if k: com[norm(k)] = float(r['Firm Committed'].replace(',', ''))
bank = [r for r in chase if a.bank_keywords and re.search(a.bank_keywords, r[2], re.I)]
dups = {(r[-2], r[-1]) for r in bank if sum(1 for y in bank if (y[-2], y[-1]) == (r[-2], r[-1])) > 1}
ents = sorted({who(i) for i in dgi}, key=str.lower)
def firm(label):
    n, e = label.split(' · ', 1); return com.get(norm(e), com.get(norm(n)))
short = [(e, firm(e) - sum(rows[i]['_a'] for i in dgi if who(i) == e) / 100) for e in ents if firm(e) is not None]
short = [(e, s) for e, s in short if s > 1]

print(f'{PNAME}: {len(dgi)} Appfolio rows, total ${total/100:,.2f}')
for k, v in sorted(cat.items(), key=lambda x: -abs(x[1])): print(f'  {k:18} {v/100:>15,.2f}  ({sum(1 for i in dgi if cl[i][0]==k)} rows)')
print(f'Chase batch deposits: {len(deps)}, matched {len(done)}; holding {PNAME}: {len({used[i] for i in dgi if i in used})}')
for i in dgi: print(f'  {fd(rows[i]["_d"])} {rows[i]["_a"]/100:>13,.2f}  {cl[i][0]:16} {ref(i) or "(no bank reference)"}')
print('NOT FOUND:', [(fd(rows[i]['_d']), rows[i]['Investing Entity'], rows[i]['_a'] / 100, cl[i][3]) for i in missing] or 'none')
print('Direct payments with a different Chase amount:', [(rows[i]['Investing Entity'], cl[i][3]) for i in dgi if cl[i][0] == 'Direct to Chase' and cl[i][3] != 'Found by TRN'] or 'none')
print('Refunds:', [(rows[i]['Investing Entity'], rows[i]['_a'] / 100, cl[i][3]) for i in dgi if cl[i][0] == 'Refund'] or 'none')
if a.investors: print('Committed but not fully paid:', [(e, round(s, 2)) for e, s in short] or 'none')
if a.bank_keywords: print(f'Other bank lines matching "{a.bank_keywords}": {len(bank)}; same-day identical amounts: {[(fd(d), v/100) for d, v in dups] or "none"}')
if not a.out: sys.exit()

# ---------- 3. workbook
wb = Workbook(); B = Font(bold=True); H = PatternFill('solid', fgColor='1F4E79'); W = Font(bold=True, color='FFFFFF')
G = PatternFill('solid', fgColor='E2EFDA'); Y = PatternFill('solid', fgColor='FFF2CC'); R = PatternFill('solid', fgColor='F8CBAD'); M = '#,##0.00'
def hdr(ws, row, vals):
    for k, v in enumerate(vals, 1):
        x = ws.cell(row, k, v); x.font = W; x.fill = H; x.alignment = Alignment(wrap_text=True, vertical='top')
def wid(ws, ws_w):
    for k, w in enumerate(ws_w): ws.column_dimensions[chr(65 + k)].width = w
ok_txt = {'Sweat equity': '● No cash expected', 'Zero row': '● $0 row', 'Internal transfer': '● No new cash', 'Refund': '✔ Refund went out', 'NOT FOUND': '✘ Not found', 'ACH pending': '● Pending'}

t = wb.active; t.title = 'Payments'
t['A1'] = f'Every {PNAME} payment in Appfolio, and where it shows up in Chase'; t['A1'].font = Font(bold=True, size=13)
hdr(t, 3, ['Received', 'Investor name · Investing entity', 'Class', 'Appfolio amount $', 'How it came in', 'Chase date', 'Chase amount $ (whole line)', 'Result', 'Note', 'Batch ID / Transaction no.'])
rw = 4
for i in sorted(dgi, key=lambda i: (rows[i]['_d'], rows[i]['Investing Entity'].lower())):
    r = rows[i]; how, cd, ca, note = cl[i]; res = ok_txt.get(how, '✔ In Chase')
    for k, v in enumerate([fd(r['_d']), who(i), r['Membership Class'], r['_a'] / 100, how, cd, ca, res, note, ref(i)], 1): t.cell(rw, k, v)
    for k in (4, 7): t.cell(rw, k).number_format = M
    t.cell(rw, 8).fill = G if res.startswith('✔') else R if res.startswith('✘') else Y
    rw += 1
LAST = rw - 1; t.cell(rw, 2, 'TOTAL').font = B; x = t.cell(rw, 4, f'=SUM(D4:D{LAST})'); x.number_format = M; x.font = B; TOT = rw
wid(t, [12, 52, 9, 15, 17, 12, 16, 18, 70, 48])

v = wb.create_sheet('By investor')
v['A1'] = 'Per investor: commitment vs. what came in'; v['A1'].font = Font(bold=True, size=13)
cats = [c for c in ['ACH batch', 'Direct to Chase', 'Sweat equity', 'Internal transfer', 'Refund', 'ACH pending', 'NOT FOUND'] if c in cat]
end, chk = chr(67 + len(cats)), chr(68 + len(cats))
hdr(v, 3, ['Investor name · Investing entity', 'Firm committed $', 'Appfolio contributed $'] + [c + ' $' for c in cats] + ['Check (should be 0)', 'Still owed vs commitment $'])
rw = 4
for e in ents:
    s = lambda c: sum(rows[i]['_a'] for i in dgi if who(i) == e and cl[i][0] == c) / 100
    vals = [e, firm(e), f"=SUMIFS(Payments!D$4:D${LAST},Payments!B$4:B${LAST},A{rw})"] + [s(c) for c in cats] + [f'=C{rw}-SUM(D{rw}:{end}{rw})', f'=IF(B{rw}="","",B{rw}-C{rw})']
    for k, val in enumerate(vals, 1): v.cell(rw, k, val).number_format = M
    rw += 1
v.cell(rw, 1, 'TOTAL').font = B
for k in range(2, len(cats) + 6):
    col = chr(64 + k); x = v.cell(rw, k, f'=SUM({col}4:{col}{rw-1})'); x.number_format = M; x.font = B
wid(v, [52, 15, 16, 15, 15, 14, 14, 13, 13, 14, 16])

c = wb.create_sheet('Chase ACH deposits')
c['A1'] = f'Chase "Net Settle" deposits holding {PNAME} money (full breakdown, all properties)'; c['A1'].font = Font(bold=True, size=13)
c['A2'] = 'Each deposit = gross ACH payments received a few days earlier, across all properties, no fees netted. Matched by amount + date (this export has no Batch IDs).'
rw = 4; DEPROWS = []
for k in sorted({used[i] for i in dgi if i in used}):
    dp = deps[k]; how, its = done[k]
    c.cell(rw, 1, f'Chase deposit {fd(dp["d"])}  ·  ${dp["a"]/100:,.2f}  ·  IND ID {dp["ind"]}  ·  TRN {dp["trn"]}  ·  match: {how}').font = Font(bold=True, size=12); rw += 1
    hdr(c, rw, ['Received', 'Investment', 'Investor name · Investing entity', 'Amount $', 'This property?']); rw += 1; s0 = rw
    for x in sorted(its, key=lambda x: (x['d'], rows[x['i']]['Investment'])):
        r = rows[x['i']]
        for j, val in enumerate([fd(r['_d']), r['Investment'], who(x['i']), r['_a'] / 100, 'Yes' if x['i'] in dgi else ''], 1): c.cell(rw, j, val)
        c.cell(rw, 4).number_format = M; rw += 1
    e0 = rw - 1
    for lab, f in [('Appfolio payments total', f'=SUM(D{s0}:D{e0})'), ('Chase deposit', dp['a'] / 100), ('Difference', f'=D{rw+1}-D{rw}'), ('Of which this property', f'=SUMIFS(D{s0}:D{e0},E{s0}:E{e0},"Yes")')]:
        c.cell(rw, 3, lab).font = B; y = c.cell(rw, 4, f); y.number_format = M; y.font = B
        if lab == 'Difference': DEPROWS.append(rw)
        rw += 1
    c.cell(rw - 2, 5, '✔ Ties out').fill = G; rw += 1
wid(c, [12, 48, 56, 14, 14])

if a.bank_keywords:
    o = wb.create_sheet('Other bank lines')
    o['A1'] = f'Other Chase lines matching "{a.bank_keywords}" (property money in/out, not investor contributions)'; o['A1'].font = Font(bold=True, size=13)
    hdr(o, 3, ['Posting date', 'Amount $', 'Chase description', 'Note', 'Transaction no.'])
    for k, r in enumerate(sorted(bank, key=lambda r: r[-2]), 4):
        note = 'Same amount, same day as another line. Confirm both were intended.' if (r[-2], r[-1]) in dups else ''
        for j, val in enumerate([fd(r[-2]), r[-1] / 100, r[2], note, trn(r[2])], 1): o.cell(k, j, val)
        o.cell(k, 2).number_format = M
        if note: o.cell(k, 4).fill = Y
    wid(o, [12, 15, 110, 45, 20])

sm = wb.create_sheet('Summary', 0)
L = [(f'{PNAME}: full reconciliation, Appfolio vs Chase', None, None),
     (f'Appfolio contributions {fd(min(rows[i]["_d"] for i in dgi))}–{fd(max(rows[i]["_d"] for i in dgi))} vs Chase {fd(min(r[-2] for r in chase))}–{fd(max(r[-2] for r in chase))}', None, None), (None, None, None),
     ('Total contributed per Appfolio', f'=Payments!D{TOT}', f'{len(dgi)} rows')]
for k in ['ACH batch', 'Direct to Chase', 'Sweat equity', 'Internal transfer', 'Refund', 'Zero row', 'ACH pending', 'NOT FOUND']:
    if k in cat: L.append((f'Of which: {k}', f'=SUMIFS(Payments!D$4:D${LAST},Payments!E$4:E${LAST},"{k}")', f'{sum(1 for i in dgi if cl[i][0]==k)} rows'))
n0 = len(L)
L += [('Explained total (everything except NOT FOUND)', f'=B4-SUMIFS(Payments!D$4:D${LAST},Payments!E$4:E${LAST},"NOT FOUND")', None),
      ('Difference (Appfolio − explained)', f'=ROUND(B4-B{n0+1},2)', None),
      ('Result', f'=IF(B{n0+2}=0,"✔ Every dollar is accounted for{", but some is still pending" if "ACH pending" in cat else ""}","✘ Check the NOT FOUND rows")', None), (None, None, None), ('Open items', None, None)]
items = [f'NOT FOUND: {who(i)} {rows[i]["_a"]/100:,.2f} on {fd(rows[i]["_d"])}' for i in missing]
items += [f'{who(i)}: {rows[i]["_a"]/100:,.2f} pending. {cl[i][3]}' for i in dgi if cl[i][0] == 'ACH pending']
items += [f'{e} has not paid ${s:,.2f} of their commitment.' for e, s in short]
items += [f'Two identical {v/100:,.2f} bank lines on {fd(d)}. Confirm both were intended.' for d, v in dups]
items += [f'{who(i)}: {cl[i][3]}' for i in dgi if cl[i][0] == 'Direct to Chase' and cl[i][3] != 'Found by TRN']
items += [f'Refund {who(i)} {rows[i]["_a"]/100:,.2f}. {cl[i][3]}' for i in dgi if cl[i][0] == 'Refund']
L += [(f'{n}. {s}', None, None) for n, s in enumerate(items or ['None'], 1)] + [(None, None, None), ('How matched', None, None),
      ('ACH: each Chase "Net Settle" deposit equals the gross ACH payments received a few days earlier across all properties, to the cent. No Batch IDs in this export, so this is amount + date. Where several investors paid the same amount, totals are certain but which deposit each one landed in is not.', None, None),
      ('Wires / transfers: found in Chase by the TRN number recorded in Appfolio.', None, None)]
for k, (x, y, z) in enumerate(L, 1):
    sm.cell(k, 1, x); q = sm.cell(k, 2, y); sm.cell(k, 3, z)
    if 4 <= k <= n0 + 2: q.number_format = M
    if x in ('Open items', 'How matched') or k in (4, n0 + 1, n0 + 2): sm.cell(k, 1).font = B
sm['A1'].font = Font(bold=True, size=14); sm.cell(n0 + 3, 2).font = B; sm.cell(n0 + 3, 2).fill = G if not missing else R
wid(sm, [70, 20, 20])
# ---------- investor status: every firm commitment on the prospect list, even with nothing in Appfolio
if a.investors:
    st = wb.create_sheet('Investor status', 1)
    st['A1'] = f'{PNAME}: every investor with a firm commitment, and where their money is'; st['A1'].font = Font(bold=True, size=13)
    hdr(st, 3, ['S.No', 'Investor', 'Investing entity', 'Firm committed $', 'Amount $', 'How sent', 'Batch ID / Transaction no.', 'In Appfolio?', 'In Chase?', 'Chase status'])
    st.sheet_properties.outlinePr.summaryBelow = False; sr = 0; mains = []
    def state(r): return f'Posted {r[1]}' if len(r) > 5 and r[5].strip() else f'Pending in Chase, dated {r[1]}'
    rw = 4
    for p in csv.DictReader(open(a.investors, encoding='utf-8-sig')):
        if p.get('Firm Committed', '--') in ('', '--'): continue
        name = person(p['Contact']); ent = next((p[k] for k in ('Investing Entity', 'Company Name') if p.get(k) not in (None, '', '--')), '')
        firm_c = round(float(p['Firm Committed'].replace(',', '')) * 100); got = 0; lines = []
        for i in dgi:
            e = rows[i]['Investing Entity']   # one person can hold several entities: match the entity, name only if it is blank
            if (norm(e) != norm(ent)) if e not in ('', '--') else who(i).split(' · ')[0] != name: continue
            how = cl[i][0]; amt = rows[i]['_a']; got += amt
            if how == 'Sweat equity': lines.append((amt, 'Sweat equity (no money sent)', '', 'Yes', 'Not expected', 'No cash'))
            elif how in ('NOT FOUND', 'ACH pending'): lines.append((amt, rows[i]['Payment Details'].strip().replace('ACH payment', 'ACH'), '', 'Yes', 'Pending' if how == 'ACH pending' else 'No', cl[i][3]))
            else:
                key = f'{deps[used[i]]["trn"]}' if i in used else trn(rows[i]['Payment Details'])
                hit = [r for r in chase if key and key in r[2]]
                lines.append((amt, 'ACH' if i in used else 'Wire / transfer', ref(i), 'Yes', 'Yes', state(hit[0]) if hit else cl[i][1]))
        last = norm(p['Contact'].split(',')[0])
        for r in chase:   # money in Chase under their name that Appfolio does not show
            if got < firm_c and r[0] == 'CREDIT' and r[-1] == firm_c - got and last in norm(r[2]):
                got += r[-1]
                lines.append((r[-1], 'Wire' if 'WIRE' in r[4] else r[4], f'TRN {trn(r[2])}', 'NO', 'Yes', state(r)))
        if got < firm_c: lines.append((firm_c - got, 'Nothing found', '', 'No', 'No', 'Still to come'))
        # one summary row per investor, payments broken down under it
        def one(vals): u = list(dict.fromkeys(vals)); return u[0] if len(u) == 1 else 'Part'
        tot = defaultdict(int)
        for l in lines:
            st_ = l[5]
            tot['No cash' if st_ == 'No cash' else 'Posted' if st_.startswith('Posted') else 'Pending' if st_.startswith(('Pending', 'Processing')) else 'Still to come'] += l[0]
        sr += 1; mains.append(rw); n = len(lines)
        head = [sr, name, ent, firm_c / 100, f'=SUM(E{rw+1}:E{rw+n})', ' + '.join(dict.fromkeys(l[1].split(' (')[0] for l in lines)), f'{n} payment{"s" if n > 1 else ""} below',
                one(l[3] for l in lines), one(l[4] for l in lines), ' · '.join(f'{k} ${v/100:,.2f}' for k, v in tot.items())]
        for j, row in enumerate([head] + [['', '', '', None, l[0] / 100] + list(l[1:]) for l in lines]):
            for k, v in enumerate(row, 1):
                x = st.cell(rw, k, v); x.alignment = Alignment(wrap_text=True, vertical='top', horizontal='center' if k == 1 else None, indent=2 if j and k == 6 else 0)
                if k in (4, 5): x.number_format = M
                if not j: x.font = B; x.fill = PatternFill('solid', fgColor='DDEBF7')
            if j:
                st.row_dimensions[rw].outlineLevel = 1
                st.cell(rw, 9).fill = G if row[8] == 'Yes' else R if row[8] == 'No' else Y
            rw += 1
        assert sum(l[0] for l in lines) >= firm_c, name
    st.cell(rw, 2, 'TOTAL').font = B
    for k, col in ((4, 'D'), (5, 'E')):
        x = st.cell(rw, k, '=' + '+'.join(f'{col}{m}' for m in mains) if mains else 0); x.font = B; x.number_format = M
    wid(st, [7, 20, 28, 15, 14, 32, 44, 12, 12, 52])

wb.save(a.out)
print('Saved', a.out)
