#!/usr/bin/env python3
"""Appfolio batch vs Chase deposit reconciliation.

  reconcile.py analyze --appfolio A.csv --chase C.csv --properties props.txt
  reconcile.py build   --appfolio A.csv --chase C.csv --properties props.txt --out out.xlsx

Matching rule: Appfolio "Batch ID" == the "IND ID" (zero-padded) on the Chase ACH credit.
Chase credits = gross of the paid payments in the batch (fees not netted, failed excluded).
"""
import argparse, csv, difflib, re, sys, hashlib
from collections import defaultdict, Counter
from datetime import datetime as dt, timedelta
from decimal import Decimal as Dc

money = lambda s: Dc(s.replace('$', '').replace(',', '').strip() or '0')
norm = lambda s: ' '.join(s.split())
q = lambda sh: "'" + sh.replace("'", "''") + "'"          # sheet name for formulas
esc = lambda s: s.replace('"', '""')                       # string inside a formula


def pdate(s):
    for f in ('%m/%d/%y', '%m/%d/%Y'):
        try: return dt.strptime(s.strip(), f)
        except ValueError: pass
    sys.exit(f'Unreadable Appfolio date: {s!r}')


def load(app_path, chase_path):
    ap = list(csv.DictReader(open(app_path, encoding='utf-8-sig')))
    need = {'Date', 'Investment', 'Investing Entity', 'Payor Name', 'Transaction ID', 'Batch ID', 'Transaction Fee', 'Paid Status', 'Amount'}
    if not ap or need - set(ap[0]): sys.exit(f'Appfolio file is missing columns: {sorted(need - set(ap[0] if ap else []))}')
    for r in ap:
        for k in ('Investment', 'Investing Entity', 'Payor Name'): r[k] = norm(r[k])
        r['_d'] = pdate(r['Date']); r['_a'] = money(r['Amount']); r['_f'] = money(r['Transaction Fee'])
        r['_b'] = int(r['Batch ID']) if r['Batch ID'].strip().isdigit() else None
        r.setdefault('Expect Funds By', '')
    ch = list(csv.DictReader(open(chase_path, encoding='utf-8-sig'), skipinitialspace=True))
    batches = {r['_b'] for r in ap if r['_b']}
    cred = []
    for r in ch:
        if r.get('Details') != 'CREDIT': continue
        i = re.search(r'IND ID:\s*0*(\d+)', r['Description']); o = re.search(r'ORIG ID:\s*(\d+)', r['Description'])
        if i and o: cred.append((int(i.group(1)), o.group(1), dt.strptime(r['Posting Date'], '%m/%d/%Y'), money(r['Amount'])))
    origs = {o for b, o, d, a in cred if b in batches}
    if not origs: sys.exit('No Chase credit has an IND ID equal to any Appfolio Batch ID - wrong files, or a different matching rule is needed.')
    chase, dups = {}, []
    for b, o, d, a in cred:
        if o not in origs: continue
        if b in chase: dups.append(b); chase[b] = (chase[b][0], chase[b][1] + a)
        else: chase[b] = (d, a)
    return ap, chase, origs, dups, len(ch)


def resolve_props(ap, wanted):
    names = sorted({r['Investment'] for r in ap}); low = {n.lower(): n for n in names}; out, warn = [], []
    for w in wanted:
        w = norm(w)
        if w.lower() in low: out.append(low[w.lower()]); continue
        close = difflib.get_close_matches(w.lower(), list(low), n=3, cutoff=0.6)
        out.append(w); warn.append((w, [low[c] for c in close]))
    return out, warn


def short_names(props):
    used, out = set(), {}
    for p in props:
        s = re.sub(r'[\[\]:*?/\\]', '', re.sub(r'^Jupiter\s+', '', p))[:28].strip() or 'Property'
        base, k = s, 2
        while s.lower() in used or s.lower() in ('summary', 'chase', 'appfolio data'): s = f'{base[:25]} {k}'; k += 1
        used.add(s.lower()); out[p] = s
    return out


def subset(items, target, cap=300000):
    reach = {0: None}
    for idx, (tid, c) in enumerate(items):
        for s in list(reach):
            t = s + c
            if t <= target and t not in reach: reach[t] = (s, idx)
        if len(reach) > cap: return None
    if target not in reach: return None
    out, s = [], target
    while s: p, i = reach[s]; out.append(items[i][0]); s = p
    return out


def analyse(ap, chase, props):
    byb = defaultdict(list)
    for r in ap:
        if r['_b']: byb[r['_b']].append(r)
    paid = {b: sum(x['_a'] for x in rs if x['Paid Status'] == 'Paid') for b, rs in byb.items()}
    cls = {}
    for b in byb:
        if b in chase: cls[b] = 'match' if chase[b][1] == paid[b] else 'mismatch'
        else: cls[b] = 'allfailed' if paid[b] == 0 else 'nochase'
    first = min(r['_d'] for r in ap)
    proc = [r for r in ap if r['Paid Status'] == 'Processing' and not r['_b']]
    ann, pend_ids = {}, {}
    for b, (d, a) in chase.items():
        if b not in byb:
            hit = subset([(r['Transaction ID'], int(r['_a'] * 100)) for r in proc], int(a * 100)) if len(proc) <= 120 else None
            if hit:
                amts = ', '.join(money_fmt(x['_a']) for x in proc if x['Transaction ID'] in hit)
                ann[b] = f'Pending: equals {len(hit)} Processing payment(s) with no batch yet ({amts})'
                for t in hit: pend_ids[t] = (b, d, a)
            elif d <= first + timedelta(days=10): ann[b] = f'Likely a batch from before the Appfolio export starts ({first:%m/%d/%y}) - re-export from earlier'
        elif cls[b] == 'mismatch' and chase[b][1] > paid[b] and min(x['_d'] for x in byb[b]) <= first + timedelta(days=3):
            ann[b] = f'Batch likely includes payments dated before the export starts ({first:%m/%d/%y}) - re-export from earlier'
    return byb, paid, cls, ann, pend_ids, first, proc


def money_fmt(x): return f'${x:,.2f}'


def report(ap, chase, origs, dups, nch, props, warn):
    byb, paid, cls, ann, pend_ids, first, proc = analyse(ap, chase, props)
    c = Counter(cls.values())
    print(f'Appfolio rows {len(ap)} | investments {len({r["Investment"] for r in ap})} | batches {len(byb)} | Processing (no batch) {len(proc)} = {money_fmt(sum(r["_a"] for r in proc))}')
    print(f'Chase rows {nch} | matched ACH deposits {len(chase)} (originator ID {", ".join(sorted(origs))}) | total {money_fmt(sum(a for d, a in chase.values()))}')
    print(f'ALL batches: exact match {c["match"]} | mismatch {c["mismatch"]} | paid but NOT in Chase {c["nochase"]} | all-failed {c["allfailed"]}')
    if dups: print('WARNING duplicate IND IDs in Chase (amounts summed):', dups)
    for b in sorted(byb):
        if cls[b] == 'mismatch': print(f'  MISMATCH {b}: Appfolio {money_fmt(paid[b])} vs Chase {money_fmt(chase[b][1])} (diff {money_fmt(chase[b][1] - paid[b])}) {ann.get(b, "")}')
    for b, (d, a) in sorted(chase.items()):
        if b not in byb: print(f'  CHASE-ONLY {b}: {d:%m/%d/%y} {money_fmt(a)} {ann.get(b, "No Appfolio batch and no explanation found")}')
    ex = Counter((r['Investing Entity'], r['Date'], r['Amount'], r['Paid Status'], r['Investment']) for r in ap)
    for k, v in ex.items():
        if v > 1: print(f'  POSSIBLE DOUBLE ENTRY x{v}: {k}')
    for w, close in warn: print(f'WARNING property not found in Appfolio: {w!r}. Closest: {close}')
    print('\nPER PROPERTY')
    for p in props:
        rows = [r for r in ap if r['Investment'] == p]
        bs = sorted({r['_b'] for r in rows if r['_b']}, reverse=True)
        k = Counter(cls[b] for b in bs)
        st = defaultdict(lambda: Dc(0))
        for r in rows: st[r['Paid Status']] += r['_a']
        print(f'- {p}: {len(rows)} txns, {len(bs)} batches -> match {k["match"]}, mismatch {k["mismatch"]}, not in Chase {k["nochase"]}, all-failed {k["allfailed"]} | Paid {money_fmt(st["Paid"])} Pending {money_fmt(st["Processing"])} Failed {money_fmt(st["Failed"])}')
        if not rows: print('    (no transactions in this export)')
    nc = defaultdict(lambda: [0, Dc(0)])
    for b in byb:
        if cls[b] == 'nochase':
            for i in {r['Investment'] for r in byb[b]}: nc[i][0] += 1; nc[i][1] += sum(r['_a'] for r in byb[b] if r['Investment'] == i and r['Paid Status'] == 'Paid')
    out = {i: v for i, v in nc.items() if i not in props}
    if out:
        print('\nOther properties with paid batches NOT in Chase (probably settle to another bank account - ask the user):')
        for i, v in sorted(out.items(), key=lambda t: -t[1][1]): print(f'  {i}: {v[0]} batches, {money_fmt(v[1])}')


def build(ap, chase, origs, props, short, out):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.formatting.rule import FormulaRule
    byb, paid, cls, ann, pend_ids, first, proc = analyse(ap, chase, props)
    F = float
    HF = PatternFill('solid', fgColor='1F3864'); HFont = Font(bold=True, color='FFFFFF')
    def hdr(ws, row, n):
        for c in range(1, n + 1):
            x = ws.cell(row, c); x.font = HFont; x.fill = HF; x.alignment = Alignment(wrap_text=True, vertical='center')
    GREEN = PatternFill('solid', bgColor='C6EFCE'); RED = PatternFill('solid', bgColor='FFC7CE'); YEL = PatternFill('solid', bgColor='FFEB9C')
    def cf(ws, rng, col, r0):
        for sym, fill in (('✔', GREEN), ('✘', RED), ('●', YEL)):
            ws.conditional_formatting.add(rng, FormulaRule(formula=[f'LEFT(${col}{r0},1)="{sym}"'], fill=fill))
    wb = Workbook(); S = wb.active; S.title = 'Summary'
    AD = "'Appfolio Data'!"
    D = wb.create_sheet('Appfolio Data')
    D.append(['Date', 'Investment', 'Investing Entity', 'Payor Name', 'Transaction ID', 'Batch ID', 'Transaction Fee', 'Paid Status', 'Amount', 'Expect Funds By']); hdr(D, 1, 10)
    for r in ap: D.append([r['_d'], r['Investment'], r['Investing Entity'], r['Payor Name'], r['Transaction ID'], r['_b'] or '--', F(r['_f']), r['Paid Status'], F(r['_a']), r['Expect Funds By']])
    for row in D.iter_rows(min_row=2):
        row[0].number_format = 'mm/dd/yyyy'; row[5].number_format = '0'; row[6].number_format = '$#,##0.00'; row[8].number_format = '$#,##0.00'
    for c, w in zip('ABCDEFGHIJ', [11, 50, 32, 26, 38, 14, 12, 11, 15, 14]): D.column_dimensions[c].width = w
    D.freeze_panes = 'A2'; D.auto_filter.ref = f'A1:J{len(ap) + 1}'
    info = {}
    BAND = PatternFill('solid', fgColor='D9E2F3'); TOT = PatternFill('solid', fgColor='F2F2F2')
    for name in props:
        sh = short[name]; rows = [r for r in ap if r['Investment'] == name]
        bs = sorted({r['_b'] for r in rows if r['_b']}, reverse=True)
        ws = wb.create_sheet(sh); info[sh] = len(bs); nm = esc(name)
        ws['A1'] = name; ws['A1'].font = Font(bold=True, size=14)
        ws['A2'] = 'One row per Appfolio batch this property has money in. "Found in Chase" = the batch ID appears on a Chase deposit. Chase deposits are gross (Appfolio fees not taken off) and one deposit can cover several properties.'
        ws['A2'].alignment = Alignment(wrap_text=True, vertical='top'); ws.merge_cells('A2:K2'); ws.row_dimensions[2].height = 32
        h = ['Batch ID', 'Payment dates', '# paid payments (this property)', 'This property: paid $', 'Whole batch: paid $ (all properties)', 'Batch shared with other properties?', 'Chase deposit $', 'Chase posting date', 'Found in Chase?', 'Difference (Chase − whole batch)', 'Result']
        for c, v in enumerate(h, 1): ws.cell(4, c, v)
        hdr(ws, 4, len(h)); ws.row_dimensions[4].height = 48
        last = 4
        if not bs: ws.cell(5, 1, 'No transactions for this property in the Appfolio export.').font = Font(italic=True); last = 5
        brow = {}
        for i, b in enumerate(bs, start=5):
            brow[b] = i; last = i
            ds = sorted(r['_d'] for r in byb[b] if r['Investment'] == name)
            dtxt = ds[0].strftime('%m/%d/%y') if ds[0] == ds[-1] else ds[0].strftime('%m/%d/%y') + ' – ' + ds[-1].strftime('%m/%d/%y')
            d = chase.get(b)
            vals = [b, dtxt,
                f'=COUNTIFS({AD}$F:$F,A{i},{AD}$B:$B,"{nm}",{AD}$H:$H,"Paid")',
                f'=SUMIFS({AD}$I:$I,{AD}$F:$F,A{i},{AD}$B:$B,"{nm}",{AD}$H:$H,"Paid")',
                f'=SUMIFS({AD}$I:$I,{AD}$F:$F,A{i},{AD}$H:$H,"Paid")',
                f'=IF(ROUND(E{i}-D{i},2)=0,"No","Yes")',
                f'=SUMIFS(Chase!$B:$B,Chase!$C:$C,A{i})',
                f'=IFERROR(INDEX(Chase!$A:$A,MATCH(A{i},Chase!$C:$C,0)),"")',
                f'=IF(COUNTIF(Chase!$C:$C,A{i})>0,"✔ Found","✘ Not found")',
                f'=IF(I{i}="✔ Found",ROUND(G{i}-E{i},2),"")',
                f'=IF(I{i}="✔ Found",IF(J{i}=0,"✔ Exact match","✘ Amount differs"),IF(E{i}=0,"● No deposit expected (all payments failed)","✘ Missing in Chase"))']
            for c, v in enumerate(vals, 1): ws.cell(i, c, v)
            ws.cell(i, 1).number_format = '0'; ws.cell(i, 8).number_format = 'mm/dd/yyyy'
            for c in (4, 5, 7, 10): ws.cell(i, c).number_format = '$#,##0.00'
        if bs:
            t = last + 1; ws.cell(t, 1, 'Total').font = Font(bold=True)
            ws.cell(t, 3, f'=SUM(C5:C{last})').font = Font(bold=True); ws.cell(t, 4, f'=SUM(D5:D{last})').font = Font(bold=True); ws.cell(t, 4).number_format = '$#,##0.00'
            cf(ws, f'A5:K{last}', 'K', 5)
        d0 = (last + 1 if bs else last) + 3
        ws.cell(3, 1, f'Who paid what in each batch: scroll to row {d0} (Payment detail by batch).').font = Font(italic=True)
        ws.cell(d0, 1, 'Payment detail by batch – who paid what, and how each batch adds up to the Chase deposit').font = Font(bold=True, size=12)
        for c, v in enumerate(['Batch ID', 'Payment date', 'Investing entity', 'Payor name', 'Amount', 'Appfolio fee', 'Status'], 1): ws.cell(d0 + 1, c, v)
        hdr(ws, d0 + 1, 7)
        cur = d0 + 2
        for b in bs:
            br = brow[b]
            for c in range(1, 8): ws.cell(cur, c).fill = BAND
            ws.cell(cur, 1, b).number_format = '0'; ws.cell(cur, 1).font = Font(bold=True)
            ws.cell(cur, 3, f'=IF(I{br}="✔ Found","Chase deposit "&TEXT(H{br},"mm/dd/yyyy")&" · "&TEXT(G{br},"$#,##0.00")&" · "&K{br},K{br})').font = Font(bold=True)
            cur += 1
            f1 = cur
            for r in sorted([r for r in rows if r['_b'] == b], key=lambda r: (r['_d'], -r['_a'])):
                for c, v in enumerate([b, r['_d'], r['Investing Entity'], r['Payor Name'], F(r['_a']), F(r['_f']), r['Paid Status']], 1): ws.cell(cur, c, v)
                ws.cell(cur, 1).number_format = '0'; ws.cell(cur, 2).number_format = 'mm/dd/yyyy'
                for c in (5, 6): ws.cell(cur, c).number_format = '$#,##0.00'
                if r['Paid Status'] != 'Paid':
                    for c in range(1, 8): ws.cell(cur, c).font = Font(color='9C0006', italic=True)
                cur += 1
            f2 = cur - 1
            ws.cell(cur, 3, 'This property – paid total').font = Font(bold=True)
            ws.cell(cur, 4, '(Failed payments are not counted)').font = Font(italic=True, color='7F7F7F')
            ws.cell(cur, 5, f'=SUMIFS(E{f1}:E{f2},G{f1}:G{f2},"Paid")'); st = cur; cur += 1
            for o in sorted({r['Investment'] for r in byb[b] if r['Investment'] != name and r['Paid Status'] == 'Paid'}):
                ws.cell(cur, 3, 'Plus other property: ' + o)
                ws.cell(cur, 5, f'=SUMIFS({AD}$I:$I,{AD}$F:$F,A{cur},{AD}$B:$B,"{esc(o)}",{AD}$H:$H,"Paid")')
                ws.cell(cur, 1, b).number_format = '0'; ws.cell(cur, 1).font = Font(color='FFFFFF'); cur += 1
            ws.cell(cur, 3, 'Whole batch paid total (all properties)').font = Font(bold=True)
            ws.cell(cur, 5, f'=SUM(E{st}:E{cur - 1})'); wt = cur; cur += 1
            ws.cell(cur, 3, 'Chase deposit').font = Font(bold=True)
            ws.cell(cur, 5, f'=G{br}'); ws.cell(cur, 4, f'=K{br}').font = Font(bold=True)
            ws.cell(cur, 6, f'=IF(I{br}="✔ Found",IF(ROUND(E{wt}-E{cur},2)=0,"✔ ties","✘ differs"),"")'); cur += 1
            for rr in range(st, cur):
                for c in range(1, 8):
                    if ws.cell(rr, c).fill.fgColor.rgb in (None, '00000000'): ws.cell(rr, c).fill = TOT
                ws.cell(rr, 5).number_format = '$#,##0.00'
            cur += 1
        oth = [r for r in rows if r['Paid Status'] != 'Paid']
        s = cur + 1
        ws.cell(s, 1, 'Payments NOT in a Chase deposit (pending or failed)').font = Font(bold=True, size=12)
        for c, v in enumerate(['Date', 'Investing entity', 'Payor', 'Amount', 'Status', 'Batch ID', 'Expected funds by', 'What it means'], 1): ws.cell(s + 1, c, v)
        hdr(ws, s + 1, 8)
        if not oth: ws.cell(s + 2, 1, 'None').font = Font(italic=True)
        for j, r in enumerate(sorted(oth, key=lambda r: r['_d'], reverse=True), start=s + 2):
            if r['Paid Status'] == 'Processing':
                note = '● Pending – Appfolio has not assigned a batch yet; funds expected by ' + r['Expect Funds By']
                if r['Transaction ID'] in pend_ids:
                    b2, d2, a2 = pend_ids[r['Transaction ID']]
                    note = f'● Pending – together with other Processing payments this equals the {d2:%m/%d/%y} Chase deposit of {money_fmt(a2)} (batch {b2}); waiting for Appfolio to assign the batch'
            else: note = 'Failed – money was not collected, so it is NOT expected in Chase (the batch total already excludes it)'
            if sum(1 for x in rows if (x['Investing Entity'], x['Date'], x['Amount'], x['Paid Status']) == (r['Investing Entity'], r['Date'], r['Amount'], r['Paid Status'])) > 1:
                note += '  ⚠ An identical payment (same entity, date, amount) also exists – confirm it is not a double entry'
            for c, v in enumerate([r['_d'], r['Investing Entity'], r['Payor Name'], F(r['_a']), r['Paid Status'], r['_b'] or '--', r['Expect Funds By'], note], 1): ws.cell(j, c, v)
            ws.cell(j, 1).number_format = 'mm/dd/yyyy'; ws.cell(j, 4).number_format = '$#,##0.00'; ws.cell(j, 6).number_format = '0'
        for c, w in zip('ABCDEFGHIJK', [16, 22, 40, 26, 22, 18, 16, 16, 14, 18, 40]): ws.column_dimensions[c].width = w
        ws.freeze_panes = 'A5'
    # Chase tab
    C = wb.create_sheet('Chase')
    hc = ['Posting date', 'Chase deposit $', 'Batch ID (from Chase "IND ID")', 'Found in Appfolio?', 'Appfolio whole-batch paid $ (all properties)', 'Difference (Chase − Appfolio)', 'Which of your properties are in this batch', 'Result', 'Note']
    C.append(hc); hdr(C, 1, len(hc)); C.row_dimensions[1].height = 48
    rev = {n: short[n] for n in props}
    for i, (b, (d, a)) in enumerate(sorted(chase.items(), key=lambda kv: (kv[1][0], kv[0]), reverse=True), start=2):
        ps = sorted({rev[r['Investment']] for r in byb.get(b, []) if r['Investment'] in rev})
        ptxt = '— (batch not in Appfolio export)' if b not in byb else (', '.join(ps) if ps else 'None – other properties only')
        C.append([d, F(a), b,
            f'=IF(COUNTIF({AD}$F:$F,C{i})>0,"✔ Found in Appfolio","✘ Not in Appfolio export")',
            f'=IF(COUNTIF({AD}$F:$F,C{i})>0,SUMIFS({AD}$I:$I,{AD}$F:$F,C{i},{AD}$H:$H,"Paid"),"")',
            f'=IF(E{i}="","",ROUND(B{i}-E{i},2))', ptxt,
            f'=IF(E{i}="",IF(I{i}<>"","● See note","✘ No Appfolio batch"),IF(F{i}=0,"✔ Exact match",IF(I{i}<>"","● See note","✘ Amount differs")))',
            ann.get(b, '')])
        C.cell(i, 1).number_format = 'mm/dd/yyyy'; C.cell(i, 2).number_format = '$#,##0.00'; C.cell(i, 3).number_format = '0'
        for c in (5, 6): C.cell(i, c).number_format = '$#,##0.00'
    lc = len(chase) + 1
    cf(C, f'A2:I{lc}', 'H', 2)
    for c, w in zip('ABCDEFGHI', [13, 16, 18, 24, 22, 18, 50, 24, 70]): C.column_dimensions[c].width = w
    C.freeze_panes = 'A2'; C.auto_filter.ref = f'A1:I{lc}'
    # Summary
    n = len(props)
    S['A1'] = f'Appfolio vs Chase – investor contribution reconciliation ({n} properties)'; S['A1'].font = Font(bold=True, size=14)
    S['A2'] = f'Appfolio export {min(r["_d"] for r in ap):%m/%d/%y} – {max(r["_d"] for r in ap):%m/%d/%y}'
    h = ['Property (tab)', 'Batches in Appfolio', '✔ Found in Chase', '✘ Not found in Chase', '● All-failed batches (no deposit expected)', 'Paid in Appfolio $', 'Pending $ (no batch yet)', 'Failed $', 'Status']
    for c, v in enumerate(h, 1): S.cell(4, c, v)
    hdr(S, 4, len(h)); S.row_dimensions[4].height = 48
    for i, name in enumerate(props, start=5):
        sh = short[name]; qq = q(sh) + '!'; k = info[sh]; rg = lambda col: f'{qq}${col}$5:${col}${4 + max(k, 1)}'; nm = esc(name)
        vals = [sh, f'=COUNT({rg("A")})', f'=COUNTIF({rg("I")},"✔ Found")', f'=COUNTIF({rg("K")},"✘*")', f'=COUNTIF({rg("K")},"●*")',
            f'=SUMIFS({AD}$I:$I,{AD}$B:$B,"{nm}",{AD}$H:$H,"Paid")', f'=SUMIFS({AD}$I:$I,{AD}$B:$B,"{nm}",{AD}$H:$H,"Processing")', f'=SUMIFS({AD}$I:$I,{AD}$B:$B,"{nm}",{AD}$H:$H,"Failed")',
            f'=IF(B{i}=0,"● No transactions in export – check",IF(D{i}>0,"✘ "&D{i}&" batch(es) need review",IF(G{i}>0,"✔ All batches match Chase · pending payments still waiting","✔ All batches match Chase")))']
        for c, v in enumerate(vals, 1): S.cell(i, c, v)
        S.cell(i, 1).hyperlink = f"#{q(sh)}!A1"; S.cell(i, 1).font = Font(color='0563C1', underline='single')
        for c in (6, 7, 8): S.cell(i, c).number_format = '$#,##0.00'
    e = 4 + n; S.cell(e + 1, 1, 'Total').font = Font(bold=True)
    for c, L in ((2, 'B'), (3, 'C'), (4, 'D'), (5, 'E'), (6, 'F'), (7, 'G'), (8, 'H')):
        S.cell(e + 1, c, f'=SUM({L}5:{L}{e})').font = Font(bold=True)
        if c >= 6: S.cell(e + 1, c).number_format = '$#,##0.00'
    cf(S, f'I5:I{e}', 'I', 5)
    empty = [short[p] for p in props if not any(r['Investment'] == p for r in ap)]
    r = e + 4; S.cell(r, 1, 'How to read this').font = Font(bold=True, size=12)
    lines = [('Batch', 'Appfolio groups payments into batches and the bank pays each batch as ONE deposit. The batch ID is the "IND ID" on the Chase deposit. One batch usually holds payments from several properties.'),
        ('Found in Chase', 'The batch ID shows up on a Chase deposit. ✔ = yes, ✘ = no.'),
        ('Exact match', 'Chase deposit = total of ALL Paid payments in that batch (all properties), to the cent. Fees are not taken off; failed payments are not included.'),
        ('All-failed batch', 'Every payment in the batch failed, so no money moved and no deposit is expected. Not a problem.'),
        ('Paid in Appfolio $', 'Money this property has actually collected (status Paid).'),
        ('Pending $', 'Payments still "Processing". Appfolio has not given them a batch yet, so they can\'t be in Chase yet. They normally arrive within ~7 days (see "Expected funds by").'),
        ('Failed $', 'Payments that bounced. Money not collected; not expected in Chase.'),
        ('Tabs', 'One tab per property (batch list, who paid what in each batch, pending/failed payments), "Chase" (every ACH deposit from the matching originator, flagged whether it is in Appfolio and which of your properties it covers) and "Appfolio Data" (all rows from the export).'),
        ('Limits', ('No transactions in the export for: ' + ', '.join(empty) + '. ' if empty else '') + f'The Chase tab lists only ACH deposits from originator ID {", ".join(sorted(origs))}; other credits (wires, transfers) are not investor batches and are left out. Each property\'s own amount is proven through its batch total, because one deposit covers several properties.')]
    for k2, (a, b) in enumerate(lines, start=r + 1):
        S.cell(k2, 1, a).font = Font(bold=True); S.cell(k2, 2, b); S.merge_cells(start_row=k2, start_column=2, end_row=k2, end_column=9)
        S.cell(k2, 2).alignment = Alignment(wrap_text=True, vertical='top'); S.row_dimensions[k2].height = 34
    for c, w in zip('ABCDEFGHI', [28, 14, 14, 16, 20, 18, 18, 16, 52]): S.column_dimensions[c].width = w
    wb._sheets = [wb['Summary']] + [wb[short[p]] for p in props] + [wb['Chase'], wb['Appfolio Data']]
    wb.save(out)
    h = hashlib.sha256(open(out, 'rb').read()).hexdigest()
    import os; print(f'saved {out}\nDrive upload reference: sha256:{h}:{os.path.abspath(out)}')


def main():
    p = argparse.ArgumentParser(); p.add_argument('cmd', choices=['analyze', 'build'])
    p.add_argument('--appfolio', required=True); p.add_argument('--chase', required=True)
    p.add_argument('--properties', required=True, help='text file, one Appfolio investment name per line')
    p.add_argument('--out', default='reconciliation.xlsx'); a = p.parse_args()
    wanted = [l.strip() for l in open(a.properties, encoding='utf-8') if l.strip() and not l.startswith('#')]
    ap, chase, origs, dups, nch = load(a.appfolio, a.chase)
    props, warn = resolve_props(ap, wanted)
    if a.cmd == 'analyze': report(ap, chase, origs, dups, nch, props, warn); return
    if warn: report(ap, chase, origs, dups, nch, props, warn); print('\nA property name above was not found. If it is a typo, fix it and re-run; if it simply has no payments yet, ignore this (its tab says so).')
    build(ap, chase, origs, props, short_names(props), a.out)


if __name__ == '__main__': main()
