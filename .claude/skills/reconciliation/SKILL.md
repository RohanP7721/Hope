---
name: reconciliation
description: Reconcile Appfolio investor contributions against a Chase bank statement, batch by batch, for a chosen list of properties, and produce a Google Sheet report (summary, one tab per property with who paid what, a Chase tab). Use whenever Rohan says reconcile, reconciliation, match Appfolio to Chase, check batches or deposits, or uploads an Appfolio payments/contributions CSV with a Chase activity CSV.
---

# Reconciliation: Appfolio ↔ Chase

Goal: prove that every Appfolio batch landed in Chase for exactly the right amount, for the properties the user names, and report it in a Google Sheet.

## What you need from the user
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
