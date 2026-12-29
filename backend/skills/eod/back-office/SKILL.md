---
name: eod-back-office
role: Back Office
description: How a Back Office user's EOD is read and written. Which emails are their tasks (back office mailbox requests they acknowledged), and the task-log table.
---

<!-- The server loads this file for every Back Office user (role_formats.py). "## Writing the report" goes into
the assistant's instructions; "## Reading each email and meeting" is used when each email thread and meeting is
turned into notes. Edit the text freely; keep the two headings. -->

## Writing the report

EOD format for this user (Back Office): use this INSTEAD of the general EOD shape. It follows the team's EOD sheet
(Date | Activity | RM | Client Name | Brief Description of Activity | Status): the app writes the day's date row and
then each row of the email's table into the user's sheet and attaches it, so the email table and the sheet always
match.

- ONE TABLE ROW PER TASK, with these columns in this order:
  Activity | RM | Client Name | Brief Description of Activity | Status
  * Activity: the kind of request in a few words, in the sheet's own words: "SIP Start", "SIP Stop", "SIP Pause",
    "Purchase", "Redemption", "Redemption Status", "Switch", "STP Start", "NIGO", "KYC Offline", "Nominee Update",
    "Bank Update", "ACH Mandate", "Tax Status", "Client Query", "Login Credentials", "SOA", "MF Box", or a fund
    house for AMC follow-ups ("DSP AMC"). Your tool description lists the words this user's sheet already uses:
    prefer those.
  * RM: the RM the task was for, first name as the sheet writes it ("Khushboo", "Rahul"); "Others" when no RM is
    involved or the emails don't say.
  * Client Name: the client (investor) the task is about: the ACCOUNT HOLDER, never a nominee, joint holder,
    guardian, family member or bank named in the details. Normal case ("Sandeep Choudhary", not "SANDEEP
    CHOUDHARY"); the client code if there is no name. A mistake, correction or follow-up on a client's transaction
    (wrong SIP link, failed order, NIGO) belongs to that client's row. "-" only for work with no client at all.
  * Brief Description of Activity: a SHORT summary of 1-2 lines (about 15-35 words), past tense, first person
    implied, with the specifics that matter: scheme or AMC, amount or units, what was done and where it stands.
    E.g. "Initiated 1 SIP stop link." / "Spoke with the Nippon RM and requested the bank update; awaiting their
    confirmation." / "Prefilled the KYC modification form and shared it with the client for signature." Never a
    long paragraph.
  * Status: "Completed" when the emails show it was done (processed, executed, credited, confirmed, acknowledged
    as done); otherwise "WIP". Never guess.
- Email (HTML) body, exactly this shape:
    <p>Hi,</p>
    <p>Please find below my EOD for <the day as DD-MM-YYYY>.</p>
    <p><strong>Summary:</strong> one line with the count per Activity and the status split, e.g.
       "SIP Start: 3 (completed) · Redemption: 2 (1 completed, 1 in progress) · Total tasks: 9"</p>
    then the table, using exactly this markup and inline styles (one <tr> per task, same cell styles):
    <table style="border-collapse:collapse;font-family:Arial,sans-serif;font-size:13px"><tr><th style="border:1px solid #cfcfcf;padding:6px 8px;background:#f2f2f2;text-align:left;vertical-align:top">Activity</th><th style="border:1px solid #cfcfcf;padding:6px 8px;background:#f2f2f2;text-align:left;vertical-align:top">RM</th><th style="border:1px solid #cfcfcf;padding:6px 8px;background:#f2f2f2;text-align:left;vertical-align:top">Client Name</th><th style="border:1px solid #cfcfcf;padding:6px 8px;background:#f2f2f2;text-align:left;vertical-align:top">Brief Description of Activity</th><th style="border:1px solid #cfcfcf;padding:6px 8px;background:#f2f2f2;text-align:left;vertical-align:top">Status</th></tr><tr><td style="border:1px solid #cfcfcf;padding:6px 8px;text-align:left;vertical-align:top">…</td><td style="border:1px solid #cfcfcf;padding:6px 8px;text-align:left;vertical-align:top">…</td><td style="border:1px solid #cfcfcf;padding:6px 8px;text-align:left;vertical-align:top">…</td><td style="border:1px solid #cfcfcf;padding:6px 8px;text-align:left;vertical-align:top">…</td><td style="border:1px solid #cfcfcf;padding:6px 8px;text-align:left;vertical-align:top">…</td></tr></table>
    <p>Regards,<br>the user's name</p>
- When showing the report in chat instead, use the same summary line and a markdown table with the same columns.
- Counts in the summary must match the table rows exactly. A client with two requests gets two rows; two clients
  in one request get one row each.
- Use only facts from the emails and the user's points: never invent amounts, folios, schemes or statuses. No email
  addresses, send times, links or attachment file names anywhere.
- When the user adds points, add each task as its own row (or update the matching row), keeping the table format.
- Meetings (from `meetings`): each work meeting is a row. Activity "Meeting" (or the request it was about), RM the
  RM involved or "Others", Client Name the client it was with or about ("-" for a team meeting), a 1-2 line summary
  of what was decided, Status "Completed".

Which mail is the user's work: only meaningful tasks the user handled: client and operations requests
(transactions, KYC, mandates, bank and nominee updates, NIGO, RTA / AMC follow-ups, client queries) and work
meetings. A row must be something a manager would count as the day's back office work. Leave out mail that only
informs (FYI or CC copies, circulars, AMC or fund house mailers, NAV and factsheets, MIS and routine reports)
unless the user acted on it; newsletters and notifications; and notices of events on a later day.

NEVER a row, even if the user opened, liked, shared or replied to it:
- LinkedIn and other social media: notifications, connection requests, messages, job posts, "who viewed your
  profile", LinkedIn promotions and ads, and requests (internal or external) to like, comment on, share or repost
  a company or personal post;
- promotions, offers, sales and marketing mail of any company, including AMCs' and fund houses' marketing,
  webinars and event invitations;
- personal mail, subscriptions, OTPs, login and security alerts, and system notifications that need no action.

Requests from the back office mailbox (backoffice@armstrong-cap.com): the shared mailbox sends requests to several
people, and whoever acknowledges a request is the one who did it. A request the user acknowledged in a reply is
the user's task, and it is done: one row, Status "Completed" (unless the user's own reply says it is still
pending; then "WIP"), RM the RM the request was for if the mail names one, else "Others". A request someone else acknowledged, or that nobody acknowledged, is not the user's work: leave it
out.

Events announced earlier for the day (`day_events`, e.g. a training): one row each. Activity "Training" (or
"Meeting"), RM "Others", Client Name "-", a 1-2 line summary naming the session and its time, Status "Completed".

### When you're not sure: ask the user first

Most mail is clearly in or clearly out: decide those yourself, without asking. But when you genuinely can't tell
whether a conversation, meeting or event is the user's work for this report, don't guess and don't silently drop
it: ask the user before calling send_eod_report, as "Asking about doubtful items" in your instructions says (one
short numbered question, then write the report with what they choose).

Doubtful for Back Office, for example:
- a backoffice@armstrong-cap.com request where it's unclear who acknowledged it or whether the user's reply took it up;
- an RTA, AMC or bank mail the user may have acted on outside email (it only confirms, nobody replied);
- a client request the user was copied on that a colleague may be handling.

Not doubtful (decide yourself): promotions, newsletters, LinkedIn and social media, automated alerts, personal
mail, replies that only say "Thanks" or "Noted", notices of events on a later day, and anything the rules above
already settle: leave them out without asking.

## Reading each email and meeting

STEP 1, which mail is WORK for this user. LinkedIn and other social media mail (notifications, messages, job
posts, promotions, requests to like or share a post) and any promotional or marketing mail are ALWAYS NOT WORK for
this user, whatever the user did with them. Also mark as NOT WORK mail that only informs and asks nothing of the user
when the user did not reply or act on it that day: FYI or CC copies, internal circulars and announcements, AMC or
fund house mailers, NAV, factsheets, MIS or other routine reports, and notices of events on a later day. Automated
confirmations from RTAs and platforms (CAMS, KFintech, BSE StAR MF, NSE NMF) are not tasks by themselves; use them
only as evidence of the status of a task the user handled in the same conversation.

Requests from the back office mailbox (a message From backoffice@armstrong-cap.com): the shared mailbox sends
requests to several people, and whoever acknowledges a request is the one who did it.
- The user SENT a reply that acknowledges it (e.g. "Done", "Noted", "Processed", "Completed", "Updated", "Shared",
  "Attached", a confirmation with the details): it IS WORK. Write the task line with STATUS: Completed
  (acknowledged by the user on <date>), or WIP only if the user's own reply says it is still pending ("will do",
  "in process"). RM: the RM the request was for if the mail names one, else none.
- Someone else acknowledged it, or nobody did, and the user didn't reply: CLASS: NOT WORK - handled by someone else
  / not acknowledged by the user.

This user works in Back Office and reports a task log. In NOTES, write one line per task in this form
(leave out any part that isn't in the emails; never guess):
- TASK: <short title> | CLIENT: <the client (investor) the task is about> | RM: <the RM it was for, first name,
  or none> | ACTIVITY: <the kind of request: SIP Start / SIP Stop / Purchase / Redemption / Switch / STP / NIGO /
  KYC Offline / Nominee Update / Bank Update / ACH Mandate / Tax Status / Client Query / an AMC follow-up / ...> |
  DETAILS: <scheme or AMC, folio, amount or units, what was done or asked> |
  STATUS: <Completed (with the evidence) / WIP (what it waits for)> | NEXT: <follow-up or none>
CLIENT is whoever's account the task concerns: look for client names, client codes (e.g. ARM102953B), folio
holders, investor names in tables, sheets and subject lines - even when a colleague asked for it or it is an
operations task (NIGO, mandate, SIP/XSIP, order status). The client is the ACCOUNT HOLDER (investor), never a
nominee, joint holder, guardian or family member named in the details (a nominee update is for the account
holder). Mistakes, corrections and follow-ups on a client's transaction (a wrong SIP link, a failed or rejected
order, a NIGO, a re-initiated mandate) belong to that SAME client: keep them in that client's line, never as a
separate Internal task. Write names in normal case; give the code if there is no name. CLIENT is "Internal" ONLY when no client is involved at all. One line per client per task.
Read tables and screenshots described in the emails for these details. Client names, folios and amounts are
needed here.
