---
name: reconciliation
description: Reconcile Appfolio investor contributions against a Chase bank statement and produce a Google Sheet report. Mode A (Investor Payments export, has Batch IDs) proves batches for several properties; Mode B (Contributions export) accounts for every dollar of one property (ACH deposits, wires by TRN, sweat equity, refunds, per-investor commitments). Use whenever Rohan says reconcile, reconciliation, match Appfolio to Chase, check batches or deposits, asks whether a property's total is all in the bank, or uploads an Appfolio payments/contributions CSV with a Chase activity CSV.
---

# Reconciliation: Appfolio ↔ Chase

Goal: prove that every Appfolio dollar landed in Chase for exactly the right amount, for the properties the user names, and report it in a Google Sheet.

## Pick the mode from the Appfolio file's columns
- **Has `Batch ID` + `Paid Status`** (Investor Payments export) → **Mode A**, batch-ID proof, multi-property. Sections below.
- **Has `Received Date` + `Payment Details`, no Batch ID** (Contributions export) → **Mode B**, full single-property reconciliation. **This is the format Rohan signed off as "exactly what I want" (7 Unit DG, Dec 2026).** Default to it when he asks to reconcile one property.

## Mode B: one property, Contributions export (the approved format)
**Files to ask for, in plain words** (he asked for simpler wording; use this):
1. Appfolio **Contributions** export, **all properties**, from **before the first payment for that property** (for a new deal: the month commitments started) to today. A one-property or short-date export misses money: one bank deposit mixes several properties, and the first round of a deal is usually months earlier.
2. **Chase** activity covering the same dates.
3. **Prospective Investors** export for that property (who committed; drives the `Investor status` tab).
4. The **single-property Contributions** export (investor names and "Expect funds by" dates).
If the total he quotes doesn't match the export, check the date range first: the first 7 DG export started 9/16 and showed only $143K of $2.34M.

**Run** (from any folder other than the data folder, with `-I`):
```
python3 -I <skill>/scripts/contrib_reconcile.py --contributions C.csv --chase B.csv --property "<exact Investment name>" \
        [--investors Prospective_Investors.csv] [--names Single_property_export.csv] [--bank-keywords "SEVEN|WEBSTER"]   # prints the analysis
python3 -I <skill>/scripts/contrib_reconcile.py ... --out <scratchpad>/<Property>_Reconciliation.xlsx
python3 -I <skill>/scripts/contrib_verify.py --contributions C.csv --chase B.csv --xlsx <that file>   # must end PROBLEMS 0
```
`--bank-keywords` = words from the property's legal entity / addresses in Chase descriptions (closing, proration, escrow wires). Upload as in Mode A step 5. Title it `<Property> – FULL Reconciliation $<total> (Appfolio vs Chase)`.

**How each Appfolio row is accounted for** (the script does all of it):
- `ACH payment` → a Chase Regions "Net Settle" deposit = gross ACH payments received ~1–9 days earlier **across all properties**, to the cent. Matched in 3 passes: whole days, then subsets in a tight window, then swapping identical-amount payments between deposits. Every deposit is asserted to tie out.
- `TRN: …` in Payment Details → the Chase line carrying that TRN (wires, RTP, online transfers). If Chase's amount differs, it lists later transfers back to the same account.
- `Sweat Equity` → no cash by design. `Transfer(ed) from/to <deal>` without TRN → internal move, no new cash.
- Negative "Refunded" rows → Chase lines found by TRN and by payee name with spaces removed (Chase writes `RajFamilyLLC`). Bounced-and-resent refunds show all three lines.
- `NOT FOUND` → anything left. Never hide it; the Summary turns red.

**Rohan's rules (Athens DG, Dec 2026). Apply to every reconciliation, in chat and in the sheet:**
1. **Start from the Prospective Investors list.** Every investor with a firm commitment appears, including anyone Appfolio does not show. Never drop one. For each: sent the money? how? in Appfolio? in Chase? posted, pending or still to come?
2. **Investor's name next to the investing entity**, always.
3. **Batch ID or transaction number with every payment.** If there is none (sweat equity, not arrived), say so.
4. **An ACH still inside Appfolio's "Expect funds by" date is pending, not missing**: "Not yet in Chase. Expected by <date>."
5. A Chase line with a blank balance is **pending**; do not call that money received.
6. **No "If not, why" column.** A wire not in Appfolio, or a memo naming another deal, goes in Summary open items.
7. **Stick to the property asked about.** Don't chase other accounts unless a transaction number links them to it.
8. Keep the full detail. A one-tab summary was "too superficial"; don't cut tabs unless he asks.

**Tabs, in this order:** `Investor status` (opens first) · `Summary` · `Payments` · `By investor` · `Other bank lines` (keep it; always pass `--bank-keywords`). **No `Chase ACH deposits` tab** in what he gets: the verifier needs it, so remove it *after* `PROBLEMS 0`, then upload that copy:
```
python3 -I -c 'import sys,openpyxl; w=openpyxl.load_workbook(sys.argv[1]); del w["Chase ACH deposits"]; w.move_sheet("Investor status",-w.sheetnames.index("Investor status")); w.active=0; w.save(sys.argv[2])' verified.xlsx final.xlsx
```
`Investor status` layout (keep it): one numbered row per investor (committed, total, how sent, overall status), payments broken down underneath, TOTAL at the bottom.
`Investor status` needs `--investors`. Names on rows with no entity, and expected-funds dates, come from `--names <single-property Contributions export>` (the all-properties export has neither), so ask for both exports.

**Open items to raise every time**: NOT FOUND rows · investors who haven't paid their full commitment · identical same-day bank lines (e.g. two $61,545.57 proration wires) · direct payments where Chase's amount differs · refunds and how they went out · that ACH matches are amount + date (identical amounts can't be told apart between deposits) and the Investor Payments export would give a batch-ID proof.

**Known answers (7 Unit DG, Dec 2026)**: HVRR (Homarjun) and Gangula (Bharath) contributed directly: $60,651.69 cash + $110,493.31 sweat equity each. Rohan confirmed these are fine; mention the 14¢ net difference once, don't chase it.

## Mode A: what you need from the user
1. **Appfolio "investor payments / contributions" CSV for ALL investments**, not one property. One bank deposit covers several properties, so a single-property export will show false mismatches. Ask for a start date a week or two before the first Chase deposit to be tested.
2. **Chase activity CSV** for the account.
3. **The properties to track** (typed, or a screenshot of the Appfolio Investment column). Copy the names exactly into a text file, one per line (see `properties.example.txt`). Appfolio names can contain double spaces or odd commas. The script collapses whitespace and suggests close matches if a name is not found.

Ask only for what is missing. Do not ask questions the files can answer.

## The rule (verified on 160 batches / 135 exact matches)
- Appfolio **Batch ID** = the **IND ID** (zero-padded) on the Chase ACH credit (Regions "Net Settle" / "Settlement").
- Chase deposit = the **gross** total of all **Paid** payments in the batch, across ALL properties. Appfolio fees are NOT netted. **Failed** payments are NOT in the deposit.
- **Processing** payments have no batch yet (`--`). They cannot be in Chase yet.
- A batch whose payments all failed has $0 paid, so no deposit is expected (not an error).
- Each property's own amount is proven through its batch total. Never claim a per-payor match against a bank line.

## Steps
1. Write the properties file, then run (from any folder other than the data folder, with `-I`):
   `python3 -I <skill>/scripts/reconcile.py analyze --appfolio A.csv --chase C.csv --properties props.txt`
2. Read the output and give the user the analysis **before** building the sheet, unless they already said to build it. Cover:
   - batches: exact match / mismatch / paid-but-not-in-Chase / all-failed
   - per property: batches found in Chase, Paid, Pending, Failed
   - open items (below)
   Then ask for the go-ahead.
3. Build: `python3 -I <skill>/scripts/reconcile.py build ... --out <scratchpad>/name.xlsx`
4. **Verify (never skip):** `python3 -I <skill>/scripts/verify.py --appfolio A.csv --chase C.csv --xlsx <that file>`
   It recalculates the workbook in LibreOffice and re-derives every number from the raw CSVs. It must end with `PROBLEMS 0`. Fix and re-run if not. Needs `openpyxl` and `soffice`.
5. Upload with `mcp__Google_Drive__create_file`: `contentMimeType` `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, `base64Content` = the `Drive upload reference` line the build prints (`sha256:<hex>:<absolute path>`; it fails without the hash). Drive converts it to a Google Sheet. Give the user the link.

## What the sheet contains
Summary (per property, plain-English legend) · one tab per property (batch table with ✔/✘/● flags, then "who paid what" per batch: investing entity, payor, amount, other properties in the batch, Chase deposit, then pending/failed payments) · Chase tab (every ACH deposit: in Appfolio? which of your properties? result, note) · Appfolio Data (all rows, formulas run off it).

## Open items to raise every time (the script prints them)
- **Properties with paid batches but no Chase deposit at all.** Likely settle to a different bank account. Ask; do not call them missing money.
- **Property with no transactions in the export**: may be a wrong filter or genuinely none yet. Ask.
- **Chase deposit with no Appfolio batch**: the script tries to match it to a set of Processing payments (subset sum) and to the start of the export range. Report that as an inference, never as fact, and say how to confirm (re-export in a day or two).
- **Mismatch near the start of the export**: batch includes payments dated before the export. Ask for an earlier start date.
- **Identical Processing payments** (same entity, date, amount): possible double entry. Flag them.
- **Failed payments**: show who and how much. Several near-identical failures from one investor are likely retries, not several lost payments (say it is an inference; the reason is only in Appfolio's transaction detail).

## How to talk to Rohan
Direct, simple, no jargon. Lead with the result. He found "Pending", "Failed" and "All-failed batch" confusing, so explain with a real example from the data:
- ✔ = the deposit is in Chase; ● = nothing is expected (pending, or every payment failed); ✘ = paid money is missing.
- **Pending** = Processing in Appfolio, no batch yet, takes about a week.
- **Failed** = never collected, so never in Chase.
- **All-failed batch** = a bundle with $0 paid, so no deposit.
Quote exact figures and double-check typos in what he quotes (he once typed $563,470.10 for $63,470.10).

## Pitfalls already hit
- A text label starting with `=` becomes a formula (`#VALUE!`). The script avoids it; keep it that way.
- A row-placement bug can shift header rows. The verifier catches it, so do not skip verification.
- Property names are matched with whitespace collapsed and case ignored. Names containing `*`, `?` or `~` would break SUMIFS criteria, so flag them.
- Chase tab covers only ACH credits from the originator(s) that carry Appfolio batch IDs; wires and transfers are excluded on purpose, so say so.
- Nothing here sends or changes money. It only reads CSVs and writes a report.
