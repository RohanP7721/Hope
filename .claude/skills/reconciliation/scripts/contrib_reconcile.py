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
import argparse, csv, json, re, sys
from datetime import datetime as D, timedelta as T
from collections import defaultdict
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

A = argparse.ArgumentParser()
A.add_argument('--contributions', required=True); A.add_argument('--chase', required=True); A.add_argument('--property', required=True)
A.add_argument('--investors'); A.add_argument('--bank-keywords'); A.add_argument('--out'); A.add_argument('--json', help='dump classified rows for contrib_simple.py')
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
deps = sorted([dict(d=r[-2], a=r[-1], ind=re.search(r'IND ID:\s*(\d+)', r[2]).group(1)) for r in chase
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
    r = rows[i]; pd = r['Payment Details'].strip(); t = re.search(r'TRN\s*:\s*(\S+)', pd)
    if r['_a'] == 0: return 'Zero row', '', None, '$0.00 row, no money involved.'
    if 'sweat' in pd.lower(): return 'Sweat equity', '', None, 'Non-cash credit. Nothing in the bank by design.'
    if r['_a'] < 0:
        lines = sorted({tuple(x[:4]) for x in chase_by_key(t and t.group(1)) + chase_by_key(re.sub(r'\W', '', r['Investing Entity']))}, key=lambda x: D.strptime(x[1], '%m/%d/%Y'))
        if 'refund' in pd.lower():
            return 'Refund', '', None, 'Chase lines: ' + ('; '.join(f'{x[1]} {x[0]} {float(x[3]):,.2f}' for x in lines) or 'none found, check manually')
        if 'transfer' in pd.lower(): return 'Internal transfer', '', None, 'Moved to another deal in Appfolio. No new cash.'
        return 'Reversal', '', None, 'Reverses an earlier Appfolio entry. No cash moved.'
    if 'transfer' in pd.lower() and not t: return 'Internal transfer', '', None, 'Moved from another deal in Appfolio. No new cash.'
    if t:
        hit = [x for x in chase if t.group(1) in x[2] and x[0] == 'CREDIT']
        if len(hit) != 1: return 'NOT FOUND', '', None, f'TRN {t.group(1)} matches {len(hit)} Chase credits'
        x = hit[0]; bo = re.search(r"B/O:\s*([A-Za-z .&'-]+?)[,\s]*(?:\d|REF:)", x[2]); note = 'Found by TRN' + (f'. Sent by {bo.group(1)}' if bo else '')
        if x[-1] != r['_a']:
            acct = re.search(r'CHK \.\.\.(\d+)', x[2])
            back = [y for y in chase if acct and y[0] == 'DEBIT' and f'...{acct.group(1)}' in y[2] and y[-2] > x[-2]] if acct else []
            note = f'Chase got {x[-1]/100:,.2f} vs Appfolio {r["_a"]/100:,.2f}.' + (' Later sent back to same account: ' + '; '.join(f'{y[1]} {float(y[3]):,.2f}' for y in back) if back else '')
        return 'Direct to Chase', fd(x[-2]), x[-1] / 100, note
    if i in used:
        k = used[i]; return 'ACH batch', fd(deps[k]['d']), deps[k]['a'] / 100, '' if done[k][0] == 'whole days' else 'Matched by amount + date; other investors may have paid the same amount'
    return 'NOT FOUND', '', None, 'No Chase deposit fits. Check Appfolio (failed / reversed?) or a later Chase file.'

cl = {i: classify(i) for i in dgi}
# pass 4: a leftover ACH payment that fits inside an unmatched deposit (lag 1-10 days, oldest deposit with room first).
# shortcut: an inference, not proof; the deposit also holds other properties' money. An all-properties export makes it exact.
room = {k: d['a'] for k, d in enumerate(deps) if k not in done}; likely = defaultdict(list)
for x in sorted([x for x in ach if x['i'] not in used], key=lambda x: (x['d'], -x['a'])):
    fit = sorted([k for k in room if 1 <= (deps[k]['d'] - x['d']).days <= 10 and room[k] >= x['a']], key=lambda k: deps[k]['d'])
    if fit: room[fit[0]] -= x['a']; likely[fit[0]].append(x)
for k, its in likely.items():
    for x in its:
        if x['i'] in cl: cl[x['i']] = ('Likely ACH (unproven)', fd(deps[k]['d']), deps[k]['a'] / 100, f'Fits inside this Chase deposit, which also holds ${room[k]/100:,.2f} not in this export (other properties). Proof needs the all-properties export.')
lik = {k: its for k, its in likely.items() if any(x['i'] in dgi for x in its)}
nonach = defaultdict(list)
for i in dgi:
    if rows[i]['Payment Details'].strip() != 'ACH payment' and rows[i]['_a']: nonach[(rows[i]['_d'], rows[i]['_a'], rows[i]['Payment Details'].strip())].append(rows[i]['Investing Entity'])
twins = [(k, v) for k, v in nonach.items() if len(v) > 1]
cat = defaultdict(int)
for i in dgi: cat[cl[i][0]] += rows[i]['_a']
total = sum(rows[i]['_a'] for i in dgi); assert sum(cat.values()) == total
missing = [i for i in dgi if cl[i][0] == 'NOT FOUND']
com = {}
if a.investors:
    for r in csv.DictReader(open(a.investors, encoding='utf-8-sig')):
        if r.get('Firm Committed', '--') not in ('', '--'): com[norm(r['Investing Entity'])] = float(r['Firm Committed'].replace(',', ''))
bank = [r for r in chase if a.bank_keywords and re.search(a.bank_keywords, r[2], re.I)]
dups = {(r[-2], r[-1]) for r in bank if sum(1 for y in bank if (y[-2], y[-1]) == (r[-2], r[-1])) > 1}
ents = sorted({rows[i]['Investing Entity'] for i in dgi}, key=str.lower)
short = [(e, com[norm(e)] - sum(rows[i]['_a'] for i in dgi if rows[i]['Investing Entity'] == e) / 100) for e in ents if norm(e) in com]
over = [(e, -s) for e, s in short if s < -1]; short = [(e, s) for e, s in short if s > 1]
classname = [e for e in ents if re.fullmatch(r'class \w+', norm(e))]   # entity typed as a membership class in Appfolio
twins = [(k, v) for k, v in twins if not all(norm(e) in com for e in v)]   # each has its own commitment -> two real investors

print(f'{PNAME}: {len(dgi)} Appfolio rows, total ${total/100:,.2f}')
for k, v in sorted(cat.items(), key=lambda x: -abs(x[1])): print(f'  {k:18} {v/100:>15,.2f}  ({sum(1 for i in dgi if cl[i][0]==k)} rows)')
print(f'Chase batch deposits: {len(deps)}, matched {len(done)}; holding {PNAME}: {len({used[i] for i in dgi if i in used})}')
print('NOT FOUND:', [(fd(rows[i]['_d']), rows[i]['Investing Entity'], rows[i]['_a'] / 100, cl[i][3]) for i in missing] or 'none')
print('Direct payments with a different Chase amount:', [(rows[i]['Investing Entity'], cl[i][3]) for i in dgi if cl[i][0] == 'Direct to Chase' and not cl[i][3].startswith('Found by TRN')] or 'none')
print('Likely in an ACH deposit (unproven):', [(fd(deps[k]['d']), deps[k]['a'] / 100, sum(x['a'] for x in its if x['i'] in dgi) / 100) for k, its in sorted(lik.items())] or 'none')
print('Identical non-ACH rows:', [(fd(k[0]), k[1] / 100, k[2], v) for k, v in twins] or 'none')
print('Refunds:', [(rows[i]['Investing Entity'], rows[i]['_a'] / 100, cl[i][3]) for i in dgi if cl[i][0] == 'Refund'] or 'none')
if a.investors: print('Committed but not fully paid:', [(e, round(s, 2)) for e, s in short] or 'none'); print('Paid more than commitment:', [(e, round(s, 2)) for e, s in over] or 'none')
print('Investing entity named like a class:', classname or 'none')
if a.bank_keywords: print(f'Other bank lines matching "{a.bank_keywords}": {len(bank)}; same-day identical amounts: {[(fd(d), v/100) for d, v in dups] or "none"}')
if a.json:
    inv = [(r['Investing Entity'], r.get('Membership', ''), float(r['Firm Committed'].replace(',', '')), r.get('Contact', '')) for r in csv.DictReader(open(a.investors, encoding='utf-8-sig'))
           if r.get('Firm Committed', '--') not in ('', '--')] if a.investors else []
    json.dump(dict(property=PNAME, commitments=inv,
                   rows=[dict(date=fd(rows[i]['_d']), entity=rows[i]['Investing Entity'], cls=rows[i]['Membership Class'], cents=rows[i]['_a'], details=rows[i]['Payment Details'].strip(),
                              how=cl[i][0], chase_date=cl[i][1], chase_amount=cl[i][2], note=cl[i][3]) for i in sorted(dgi, key=lambda i: (rows[i]['_d'], rows[i]['Investing Entity'].lower()))]),
              open(a.json, 'w'), indent=1)
if not a.out: sys.exit()

# ---------- 3. workbook
wb = Workbook(); B = Font(bold=True); H = PatternFill('solid', fgColor='1F4E79'); W = Font(bold=True, color='FFFFFF')
G = PatternFill('solid', fgColor='E2EFDA'); Y = PatternFill('solid', fgColor='FFF2CC'); R = PatternFill('solid', fgColor='F8CBAD'); M = '#,##0.00'
def hdr(ws, row, vals):
    for k, v in enumerate(vals, 1):
        x = ws.cell(row, k, v); x.font = W; x.fill = H; x.alignment = Alignment(wrap_text=True, vertical='top')
def wid(ws, ws_w):
    for k, w in enumerate(ws_w): ws.column_dimensions[chr(65 + k)].width = w
ok_txt = {'Sweat equity': '● No cash expected', 'Zero row': '● $0 row', 'Internal transfer': '● No new cash', 'Refund': '✔ Refund went out', 'Reversal': '● No cash (reversal)', 'Likely ACH (unproven)': '⚠ Likely, unproven', 'NOT FOUND': '✘ Not found'}

t = wb.active; t.title = 'Payments'
t['A1'] = f'Every {PNAME} payment in Appfolio, and where it shows up in Chase'; t['A1'].font = Font(bold=True, size=13)
hdr(t, 3, ['Received', 'Investing entity', 'Class', 'Appfolio amount $', 'How it came in', 'Chase date', 'Chase amount $ (whole line)', 'Result', 'Note'])
rw = 4
for i in sorted(dgi, key=lambda i: (rows[i]['_d'], rows[i]['Investing Entity'].lower())):
    r = rows[i]; how, cd, ca, note = cl[i]; res = ok_txt.get(how, '✔ In Chase')
    for k, v in enumerate([fd(r['_d']), r['Investing Entity'], r['Membership Class'], r['_a'] / 100, how, cd, ca, res, note], 1): t.cell(rw, k, v)
    for k in (4, 7): t.cell(rw, k).number_format = M
    t.cell(rw, 8).fill = G if res.startswith('✔') else R if res.startswith('✘') else Y
    rw += 1
LAST = rw - 1; t.cell(rw, 2, 'TOTAL').font = B; x = t.cell(rw, 4, f'=SUM(D4:D{LAST})'); x.number_format = M; x.font = B; TOT = rw
wid(t, [12, 36, 9, 15, 17, 12, 16, 18, 70])

v = wb.create_sheet('By investor')
v['A1'] = 'Per investor: commitment vs. what came in'; v['A1'].font = Font(bold=True, size=13)
cats = ['ACH batch', 'Direct to Chase', 'Likely ACH (unproven)', 'Sweat equity', 'Internal transfer', 'Reversal', 'Refund', 'NOT FOUND']
LC = chr(67 + len(cats)); CK = chr(68 + len(cats)); OW = chr(69 + len(cats))   # last category col, check col, owed col
hdr(v, 3, ['Investing entity', 'Firm committed $', 'Appfolio contributed $'] + [c + ' $' for c in cats] + ['Check (should be 0)', 'Still owed vs commitment $'])
rw = 4
for e in ents:
    s = lambda c: sum(rows[i]['_a'] for i in dgi if rows[i]['Investing Entity'] == e and cl[i][0] == c) / 100
    vals = [e, com.get(norm(e)), f"=SUMIFS(Payments!D$4:D${LAST},Payments!B$4:B${LAST},A{rw})"] + [s(c) for c in cats] + [f'=C{rw}-SUM(D{rw}:{LC}{rw})', f'=IF(B{rw}="","",B{rw}-C{rw})']
    for k, val in enumerate(vals, 1): v.cell(rw, k, val).number_format = M
    rw += 1
v.cell(rw, 1, 'TOTAL').font = B
for k in range(2, len(cats) + 6):
    col = chr(64 + k); x = v.cell(rw, k, f'=SUM({col}4:{col}{rw-1})'); x.number_format = M; x.font = B
wid(v, [38, 15, 16] + [14] * len(cats) + [14, 16])

c = wb.create_sheet('Chase ACH deposits')
c['A1'] = f'Chase "Net Settle" deposits holding {PNAME} money (full breakdown, all properties)'; c['A1'].font = Font(bold=True, size=13)
c['A2'] = 'Each deposit = gross ACH payments received a few days earlier, across all properties, no fees netted. Matched by amount + date (this export has no Batch IDs).'
rw = 4; DEPROWS = []
for k in sorted({used[i] for i in dgi if i in used}):
    dp = deps[k]; how, its = done[k]
    c.cell(rw, 1, f'Chase deposit {fd(dp["d"])}  ·  ${dp["a"]/100:,.2f}  ·  IND ID {dp["ind"]}  ·  match: {how}').font = Font(bold=True, size=12); rw += 1
    hdr(c, rw, ['Received', 'Investment', 'Investing entity', 'Amount $', 'This property?']); rw += 1; s0 = rw
    for x in sorted(its, key=lambda x: (x['d'], rows[x['i']]['Investment'])):
        r = rows[x['i']]
        for j, val in enumerate([fd(r['_d']), r['Investment'], r['Investing Entity'], r['_a'] / 100, 'Yes' if x['i'] in dgi else ''], 1): c.cell(rw, j, val)
        c.cell(rw, 4).number_format = M; rw += 1
    e0 = rw - 1
    for lab, f in [('Appfolio payments total', f'=SUM(D{s0}:D{e0})'), ('Chase deposit', dp['a'] / 100), ('Difference', f'=D{rw+1}-D{rw}'), ('Of which this property', f'=SUMIFS(D{s0}:D{e0},E{s0}:E{e0},"Yes")')]:
        c.cell(rw, 3, lab).font = B; y = c.cell(rw, 4, f); y.number_format = M; y.font = B
        if lab == 'Difference': DEPROWS.append(rw)
        rw += 1
    c.cell(rw - 2, 5, '✔ Ties out').fill = G; rw += 1
wid(c, [12, 48, 40, 14, 14])

if a.bank_keywords:
    o = wb.create_sheet('Other bank lines')
    o['A1'] = f'Other Chase lines matching "{a.bank_keywords}" (property money in/out, not investor contributions)'; o['A1'].font = Font(bold=True, size=13)
    hdr(o, 3, ['Posting date', 'Amount $', 'Chase description', 'Note'])
    for k, r in enumerate(sorted(bank, key=lambda r: r[-2]), 4):
        note = 'Same amount, same day as another line. Confirm both were intended.' if (r[-2], r[-1]) in dups else ''
        for j, val in enumerate([fd(r[-2]), r[-1] / 100, r[2], note], 1): o.cell(k, j, val)
        o.cell(k, 2).number_format = M
        if note: o.cell(k, 4).fill = Y
    wid(o, [12, 15, 110, 45])

sm = wb.create_sheet('Summary', 0)
L = [(f'{PNAME}: full reconciliation, Appfolio vs Chase', None, None),
     (f'Appfolio contributions {fd(min(rows[i]["_d"] for i in dgi))}–{fd(max(rows[i]["_d"] for i in dgi))} vs Chase {fd(min(r[-2] for r in chase))}–{fd(max(r[-2] for r in chase))}', None, None), (None, None, None),
     ('Total contributed per Appfolio', f'=Payments!D{TOT}', f'{len(dgi)} rows')]
for k in ['ACH batch', 'Direct to Chase', 'Likely ACH (unproven)', 'Sweat equity', 'Internal transfer', 'Reversal', 'Refund', 'Zero row', 'NOT FOUND']:
    if k in cat: L.append((f'Of which: {k}', f'=SUMIFS(Payments!D$4:D${LAST},Payments!E$4:E${LAST},"{k}")', f'{sum(1 for i in dgi if cl[i][0]==k)} rows'))
n0 = len(L)
NF = f'SUMIFS(Payments!D$4:D${LAST},Payments!E$4:E${LAST},"NOT FOUND")'
L += [('Explained total (proven in Chase, or no cash expected)', f'=B4-{NF}-SUMIFS(Payments!D$4:D${LAST},Payments!E$4:E${LAST},"Likely ACH (unproven)")', None),
      ('Difference (Appfolio − explained)', f'=ROUND(B4-B{n0+1},2)', None),
      ('Result', f'=IF(B{n0+2}=0,"✔ Every dollar is accounted for",IF({NF}=0,"⚠ "&TEXT(B{n0+2},"$#,##0.00")&" likely in Chase but not yet proven (see open items)","✘ Check the NOT FOUND rows"))', None), (None, None, None), ('Open items', None, None)]
items = [f'NOT FOUND: {rows[i]["Investing Entity"]} {rows[i]["_a"]/100:,.2f} on {fd(rows[i]["_d"])}' for i in missing]
items += [f'Chase deposit {fd(deps[k]["d"])} ${deps[k]["a"]/100:,.2f}: this property\'s ${sum(x["a"] for x in its if x["i"] in dgi)/100:,.2f} ({sum(1 for x in its if x["i"] in dgi)} payments) fits inside{f", with ${sum(x['a'] for x in its if x['i'] not in dgi)/100:,.2f} from other properties in this export" if any(x['i'] not in dgi for x in its) else ""}, leaving ${room[k]/100:,.2f} that is not in this export (other properties). Likely, not proven: needs the all-properties Contributions export.' for k, its in sorted(lik.items())]
items += [f'Identical rows on {fd(k[0])}: {k[1]/100:,.2f} "{k[2]}" for {" / ".join(v)}. Check for a double entry.' for k, v in twins]
items += [f'{e} has not paid ${s:,.2f} of their commitment.' for e, s in short]
items += [f'{e} has contributed ${s:,.2f} MORE than their firm commitment of ${com[norm(e)]:,.2f}. Refund due, or the commitment needs updating.' for e, s in over]
items += [f'Investing entity is named "{e}" in Appfolio. Looks like a membership class typed into the entity field; rename it to the real investor.' for e in classname]
items += [f'Two identical {v/100:,.2f} bank lines on {fd(d)}. Confirm both were intended.' for d, v in dups]
items += [f'{rows[i]["Investing Entity"]}: {cl[i][3]}' for i in dgi if cl[i][0] == 'Direct to Chase' and not cl[i][3].startswith('Found by TRN')]
third = [i for i in dgi if cl[i][0] == 'Direct to Chase' and 'Sent by ' in cl[i][3] and not set(norm(cl[i][3].split('Sent by ')[1]).split()) & set(norm(rows[i]['Investing Entity']).split())]
items += [f'{rows[i]["Investing Entity"]} {rows[i]["_a"]/100:,.2f} wire was sent by {cl[i][3].split("Sent by ")[1]}, a different name. Confirm the third-party payment is fine.' for i in third]
items += [f'Refund {rows[i]["Investing Entity"]} {rows[i]["_a"]/100:,.2f}. {cl[i][3]}' for i in dgi if cl[i][0] == 'Refund']
L += [(f'{n}. {s}', None, None) for n, s in enumerate(items or ['None'], 1)] + [(None, None, None), ('How matched', None, None),
      ('ACH: each Chase "Net Settle" deposit equals the gross ACH payments received a few days earlier across all properties, to the cent. No Batch IDs in this export, so this is amount + date. Where several investors paid the same amount, totals are certain but which deposit each one landed in is not.', None, None),
      ('Wires / transfers: found in Chase by the TRN number recorded in Appfolio.', None, None)]
for k, (x, y, z) in enumerate(L, 1):
    sm.cell(k, 1, x); q = sm.cell(k, 2, y); sm.cell(k, 3, z)
    if 4 <= k <= n0 + 2: q.number_format = M
    if x in ('Open items', 'How matched') or k in (4, n0 + 1, n0 + 2): sm.cell(k, 1).font = B
sm['A1'].font = Font(bold=True, size=14); sm.cell(n0 + 3, 2).font = B; sm.cell(n0 + 3, 2).fill = R if missing else Y if lik else G
wid(sm, [70, 20, 20])
wb.save(a.out)
print('Saved', a.out)
