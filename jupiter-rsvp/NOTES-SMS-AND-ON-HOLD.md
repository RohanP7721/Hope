# Jupiter Holiday Party: SMS / WhatsApp, and on-hold work

Read this first when the user says "let's continue our conversation about SMS" (or WhatsApp, texts, or the on-hold items).

Last updated: 2026-12-04.

## Where things stand

- Email invitations: working. About 3,000 investors, sent in phases. Gmail allows about 1,500 per day from the script.
- Dashboard, one-tap RSVP, scanner protection, calendar invites, calendar-response sync, reminders (automatic Dec 9 and 11 only for Yes/Maybe, the Dec 5 one was dropped on request; per-person "Turn off auto-reminders" stored as a `noremind` tag; manual to ticked people, matched to their answer): all live.

## SMS / WhatsApp decision

**WhatsApp was ruled out.** Meta has paused WhatsApp *marketing* template messages to US (+1) numbers since April 2025, and as of mid-2026 the pause is still in effect with no end date. An event invitation is marketing. Labelling it "utility" to get around this would break Meta policy, so we didn't. Re-check this before revisiting; Meta could lift the pause.

**SMS was chosen**, through Twilio using a **verified toll-free number** (not 10DLC: no monthly campaign fees, which suits a one-off event).

User's answers (2026-11-18):
- All numbers are US.
- Jupiter has a Meta Business account (only relevant if WhatsApp becomes possible again).
- About $100 to $150 budget OK on a company card.
- Send to all 3,000.
- Consent: investors agreed by signing up to the investor portal.

## What's built (code is in apps-script/Code.gs and Dashboard.html)

- **Sheet:** columns `Phone`, `SMS Status` and `SMS Sent At` are added automatically at the far right of Guests.
- **Dashboard:**
  - A **Send SMS** window: Twilio setup (Account SID, Auth Token, toll-free number, stored in Script Properties, not the sheet).
  - Who: everyone with a phone / only no answer yet / a phase.
  - A poster tick box (sends as MMS), a preview with an estimated cost, a test send, and batched sending.
- **Text** (editable in Edit text & poster, field `sms_text`), 2 SMS segments:
  "Jupiter Texas: Hi {first_name}, you & your family are invited to our Holiday Party, Sat Dec 12, 6PM, Plano TX. RSVP: {link} Reply STOP to opt out."
- **Link:** opens `choosePage_` with the usual RSVP buttons. Opening the page saves nothing; only a tap saves an answer, through the same scanner-protected tap page. Answers land on the same dashboard.
- **Handling:**
  - Nobody is texted twice.
  - Duplicate numbers get one text.
  - STOP replies (Twilio error 21610) are marked "Opted out".
  - Landlines (21211/21614) are marked "Failed: not a mobile number".
  - Both are skipped on future sends.
- **Guide:** Part S of guide/index.html has the setup steps, with copy-paste answers for the toll-free verification form, a privacy-policy sentence, and a VLOOKUP formula to pull phones in by email.

## What the user still has to do (not yet confirmed done)

1. Get a screenshot of the portal sign-up consent and make sure a privacy policy exists on jupitertexas.com.
2. Set up Twilio: create the account, upgrade it, add $150, buy a toll-free number (SMS + MMS), and submit toll-free verification. Twilio says about 3 business days; it can take up to 2 weeks. The party is Dec 12, so this is the deadline risk.
3. Update the code and redeploy both deployments (Tracking + Dashboard) with a New version.
4. Fill in the Phone column.
5. Connect Twilio in the dashboard, send a test once it's verified, then send.

Nothing about SMS has been tested against the real Twilio service yet; only simulated responses.

## Shared invitation link for friends (built 2026-11-19)

- One link for everyone: `<Tracking URL>?invite=friends`. It opens `openInvitePage_`: the poster, the `open_body` text (editable), event details, a name box and the RSVP buttons.
- `openRsvp(name, …)` adds or updates a Guests row with Phase "Friends (link)" and Invite Status "Sent", so they're never emailed. The same name again updates that row. A name is required, so scanners can't answer.
- After answering, the page offers Add to Google Calendar (template link) and Apple/Outlook (`?api=ics`, with 7/3/1-day alarms).

## View-only dashboard for the boss (built 2026-11-22)

- Owner clicks **Share view-only** and adds emails. They're stored in the Script Property `VIEWERS`. They must be jupitertexas.com accounts, because the Dashboard deployment is "Anyone within Jupiter Texas".
- Viewers open the same dashboard link. `doGet` gives them role 'viewer': no send/edit controls, no Emails / SMS / Maybe reason / Last activity / Check columns, "Phase" shown as **Via** (Email, or WhatsApp for Friends (link)), and a Notes column.
- Notes are stored in a **Notes** tab (Time, Investor, Email, Token, Note, Written by). The owner sees them in a Notes column, with a "Has notes" filter and in the CSV export. The owner can preview the viewer page with `?view=boss`.

- **Secret view-only link** (for a boss on personal Gmail): `<Tracking URL>?view=boss&key=<VIEW_KEY>`. No login needed. It's created and renewed under Share view-only, and renewing kills the old link. `getDashboardView` sends no RSVP tokens, phones or internal flags. Notes are written with `addNoteView` and tagged "(view-only link)". The Tracking deployment must run v7+ code (PING_REPLY `jupiter-rsvp-ok-v7`).

## Texas filter (built 2026-12-04)

- `TEXAS_INVESTORS` in Code.gs comes from the AppFolio export (168 unique names with their cities). It's matched to guests by first + last name (`nameKey_`), because the export has no emails.
- The dashboard's gold **Texas** chip is a switch that combines with the other filters. The city shows next to the email. Texas names not found on the guest list are listed (hover) when the switch is on. The boss view gets the city too.

## WhatsApp invitations from the dashboard (built 2026-12-04)

- Phones are read from a private CSV in Google Drive (`CONFIG.PHONES_FILE_ID`, owned by the connector account, shared read-only with info@), or from a **Phones** tab if one exists. The CSV holds Email, Name, Phone from the contacts export. They're never in code, because the repo is public. They're matched to guests by email.
- The dashboard's **WhatsApp** column has a "Send on WhatsApp" button that opens `wa.me/<number>?text=<whatsapp_text>` (editable) with `{link}` = `CONFIG.WHATSAPP_LINK?name=First+Last`. Clicking it tags the guest 'wa' (not counted as an email) and logs it. There's also a "WhatsApp sent" filter.
- `openRsvp` now updates the investor's own row when exactly one non-friends guest has that exact name, so there are no duplicate rows. This needs the **friends** deployment on a New version.
- Rows created before that fix are merged every 5 minutes (`mergeLinkDuplicates_`): a "Friends (link)" row whose name matches exactly one investor copies its answer onto the investor's row (unless the investor answered later), tags the investor 'wa', and tags the link row 'merged'. **Nothing is deleted** (user's rule): `readGuests_` just skips 'merged' rows. Logged in Activity as "(merged)".
- Shared-link rows have no email, so their WhatsApp phone is matched by name (first|last) when the name is unique in the contacts file.

## On hold (user asked to finish email invitations first; do nothing until asked)

1. **Confirmation email for every tap:** anyone who taps any option gets a short "we got your answer" email, sent a few minutes later with the calendar invite, once per answer change.
2. **Team summary calendar event:** one event on info@'s calendar with no guests, showing a live headcount and the attendee list. Keep per-guest events for investors, for privacy and to avoid spamming them with "updated invitation" emails. Recommended over one shared event.
3. **Rename sheet columns:** "Opened" becomes "Email arrived" and "Open Count" becomes "Times loaded", because the team confused Opened=Yes with an RSVP.
4. **Grey out the Send button** when the daily Gmail limit is 0.

## Scanner leak found (2026-12-09)

- Activity log showed ~33 investors whose answers came from scanner bursts (every button within seconds, Windows Chrome UAs 151-155) on Nov 17/19 that still got saved: parallel taps slip past tapRsvp's per-tap check. These inflated the headcount (~54 seats).
- Dec 9 22:23-22:25: a Windows browser set 19 of those fake-Yes investors to "Can't make it", one tap each. User says someone on the team may have been in info@'s mail.
- Fix (v11): `clearScannerBursts_` in the 5-minute trigger clears an answer saved inside a 3+-button burst (last 30 minutes only).
- Pending user decision: reset the 21 burst-affected investors to "no answer" (they never really answered) instead of Yes or Can't make it.
- Correction: the Dec 9 22:23 clicks were NOT the team. They came seconds after the automatic 3-day reminder (sendReminders_ fired then) and were the recipients' email scanners clicking links. v12: automatic reminders now log "(email sent)", and tapRsvp ignores any tap within FRESH_EMAIL_SECONDS (180) of an email to that guest.

## Boss page outside Google (2026-12-10)

- Apps Script pages fail with "unable to open the file" when the viewer is signed in to several Google accounts. Fix: `boss/index.html` is a plain page served from this repo by htmlpreview.github.io (pinned to commit bcebd84; githack shows an interstitial, TinyURL refuses htmlpreview links, so the link stays long), reading `?api=view&key=` JSON (`bossJson_`, no emails) from the Boss View deployment with credentials omitted. The key sits in the URL #hash. The Boss View deployment must run v13+.
