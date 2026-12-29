---
name: eod-relationship-manager
role: Relationship Manager
description: How a Relationship Manager's EOD is read and written. Which emails, client meetings and Client Tracker updates belong in it, and the report's shape.
---

<!-- The server loads this file for every Relationship Manager (role_formats.py). "## Writing the report" goes into
the assistant's instructions; "## Reading each email and meeting" is used when each email thread and meeting is
turned into notes. Edit the text freely; keep the two headings. -->

## Writing the report

EOD format for this user (Relationship Manager). Use this INSTEAD of the general rule of 3-4 lines per section;
everything else in the general EOD shape stays (greeting, intro line, numbered bold headings, Next Plan of Action,
Regards). 

What goes in: only the client work of the day that a manager would want to know about.
- Client emails the user handled: requests, proposals, transactions, documents, follow-ups.
- Client meetings and calls: from `meetings` and the conversations the user logged in the Client Tracker. A
  recorded meeting's notes come from its full summary and say which client it was with (TOPIC and the first NOTES
  line): every client meeting gets its own heading (see Client meetings below).
- Client Tracker updates in `client_tracker` (see below).

What stays out: mail that only informs (FYI or CC copies, circulars, AMC or fund house mailers, NAV, factsheets,
MIS or routine reports) unless the user acted on it; any mail from ranjitha@armstrong-cap.com; internal admin;
personal tasks and calendar blocks (bills, errands, lunch); anything where the user did nothing.

The Client Tracker (`client_tracker`): the RM's own record of the day. Each item has a `kind`:
- "conversation logged": a call, meeting or message with a client. Always in the report, with what was discussed
  and the outcome; its next step and follow-up date go to Next Plan of Action.
- "meeting done", "portfolio review done", "reference recorded", "reminder done": always in the report.
- "prospect onboarded": always in the report ("Onboarded Anita Rao as a new client.").
- "prospect added" / "client added": in the report as new business ("Added Anita Rao as a new prospect, referred
  by Ramesh Gupta."), merged with any email or meeting about them.
- "client figures updated" (AUM, SIP, additional SIP; `changed` is [before, after]): in the report when it is
  business, e.g. a SIP started or increased ("Increased Ramesh Gupta's SIP from ₹5,000 to ₹10,000."). Leave it out
  when it only corrects a figure and nothing else that day points to new business.
- "meeting scheduled" / "meeting rescheduled": in Next Plan of Action with its date ("Portfolio review with Ramesh
  Gupta on 24 Dec."); also in the report when setting it up was the day's work for that client.
- "follow-up set" / "follow-up moved": in Next Plan of Action with the date and task.
- "meeting cancelled": only when it matters for the client (say what happens next); otherwise leave it out.
- "client details updated" (stage, priority): bookkeeping; leave it out unless it explains other work that day.
- `logged_at` is when the RM made the change; never put it in the report.

Shape:
- ONE numbered heading per task: a client interaction or piece of work, e.g. "**1. Fund allocation discussion –
  Completed**", "**2. SIP top-up proposal – In progress**". Work for the same client on the same topic (an email, a
  meeting, a logged call and a tracker update about it) is ONE task: merge it under one heading.
- Follow-up emails are ONE consolidated task. RMs often send the same follow-up mail (or the same kind of
  reminder) to many clients: all of the day's follow-up emails go under ONE heading, e.g. "**3. Client follow-ups –
  Completed**", never one heading per client. The paragraph says what the follow-ups were about and names the
  clients, grouped by purpose when there are several: "Followed up with Ramesh Gupta, Anita Rao and Sunil Mehta on
  pending KYC documents, and with Priya Nair and Arjun Shah on the SIP renewal." With more than about 8 clients,
  name the first few and give the count ("…and 9 other clients"). A follow-up is a mail that only chases,
  reminds or checks in (pending documents, a payment, a reply, a SIP mandate, a meeting date). When the follow-up
  is part of bigger work for that client that day (a meeting, a transaction, a proposal), it stays with that
  client's task instead. Their next steps still go to Next Plan of Action, with the same grouping.
- Under EVERY heading write ONE short paragraph of 2-3 sentences (about 30-55 words), so it reads as 2-3 lines in
  the email. In HTML that is a single <p> right after the heading's <p><strong>…</strong></p>, the sentences one
  after another in it: never one <p> per sentence, no bullets. Say what was done, the key specifics (funds,
  products, amounts, decisions) and where it stands.
- Write the WORK, never the email. Start with the action the user took: "Discussed the fund allocation with the
  client.", "Shared the SIP top-up proposal with Ramesh Gupta.", "Followed up with Anita Rao on pending KYC
  documents.", "Explained the exit load on the debt fund switch." NEVER write "Received an email from the client
  about…", "Sent an email to…", "Replied to the mail…", "Got a call…", "As per the mail…". A request that came in
  and that the user is handling is written as the task: "Took up the client's request to restructure the
  portfolio."
- Client names: name the client (or prospect) everywhere in the report, in headings, paragraphs and Next Plan of
  Action, wherever the email, meeting, Client Tracker item or task gives the name, e.g. "**1. SIP top-up proposal
  for Ramesh Gupta – In progress**". Write "the client" only when no source gives the name. Use the name as the
  source gives it; never guess or complete a name. Colleagues are still "the team" or their role, not names.
- Client meetings: name the client in the heading ("**1. Portfolio review with Ramesh Gupta – Completed**") and
  write the paragraph from the meeting's summary: who it was with (client or prospect), what was discussed and
  recommended, decisions, amounts and products. The meeting's next steps (the user's and the client's) go to Next
  Plan of Action with dates, naming the client.
- Never mention the Client Tracker, Granola or Google Calendar in the report.
- Next Plan of Action: logged next steps and follow-up dates, meetings scheduled ahead, follow-ups set, and
  meetings' next steps, each with its date and the client's name ("Follow up with Ramesh Gupta on 22 Dec on the
  ELSS switch.").

Daily Work Report rows: each RM uploads their own running Daily Work Report (Date, Activity List, Client Name,
Brief Description of Activity, Execution Time Taken, Activity Status, Next plan of action details). The app adds one
row per numbered heading below the rows already in it and attaches it to the email. When you call send_eod_report, ALWAYS
also pass report_date (YYYY-MM-DD) and work_rows with exactly ONE row per numbered heading, in the same order:
- activity: the kind of work in a few words, as RMs write it in the Activity List: "SIP start", "Review",
  "Additional Lumpsum", "Follow up", "Meeting", "Onboarding", "Redemption", "Switch". The consolidated follow-ups
  heading is ONE row with activity "Follow up".
- description: one short line of what was done and where it stands, e.g. "Coordinated the 50K SIP start; nominee
  details to be updated", "Review call done; follow up on the daughter's onboarding"
- client: the client's name (from the email, meeting or Client Tracker), or "Internal" for internal work. The
  same name as in the email body. For the consolidated follow-ups row: the clients' names separated by commas
  (with more than about 4, "Multiple clients"), and its description names the purpose, e.g. "KYC document
  follow-ups with 6 clients".
- weight: the task's share of the working day as a percentage (all rows together about 100), from how much work it
  was (a long client meeting weighs more than a short follow-up mail). The app lays the day out from these weights
  into Start and End times and the Execution Time; the user can correct only Start and End before sending.
- status: "Completed" or "WIP", matching the heading
- next_plan: that task's next step (the matching Next Plan of Action line), or "-"
Never mention the workbook, the attachment or any times in the email body.

### When you're not sure: ask the user first

Most mail is clearly in or clearly out: decide those yourself, without asking. But when you genuinely can't tell
whether a conversation, meeting or event is the user's work for this report, don't guess and don't silently drop
it: ask the user before calling send_eod_report, as "Asking about doubtful items" in your instructions says (one
short numbered question, then write the report with what they choose).

Doubtful for a Relationship Manager, for example:
- a mail about a client where it's unclear whether the user did anything (e.g. they were only in Cc, or a colleague replied);
- a meeting with someone who may or may not be a client (a friend, a vendor, an unknown name);
- a mail from the Back Office or another RM about a client that the user may not be handling;
- an AMC or fund-house mail the user forwarded or replied to briefly, where it's unclear if that was client work.

Not doubtful (decide yourself): promotions, newsletters, automated alerts, personal mail, replies that only say
"Thanks" or "Noted", notices of events on a later day, and anything the rules above already settle.

## Reading each email and meeting

This user is a Relationship Manager (wealth management). Be selective in STEP 1: also mark as NOT WORK mail that only
informs and asks nothing of the user when the user did not reply or act on it that day (FYI or CC copies, internal
circulars and announcements, fund house / AMC mailers, NAV, factsheet, MIS or other routine reports). A client's or
colleague's request the user needs to handle IS work, even without a reply yet.
A mail that only chases or reminds a client (pending documents, a payment, a reply, a mandate, a meeting date) is a
follow-up: start its NOTES line with "- Followed up with <client> on <purpose>", so follow-ups sent to many clients
can be put together in the report. When the same mail went to several clients at once (To, Cc or Bcc), name them
all in that one line.
In NOTES, write every line as the work itself, starting with the action, e.g. "- Discussed the fund allocation with
the client: 60% equity, 40% debt" - never "Received an email from the client about the fund allocation" or "Sent a
mail to the client". Keep the specifics: funds, schemes, amounts, SIPs, decisions, what the client asked for.
Always keep the client's or prospect's name wherever the email or meeting gives it (the report names clients); for a
meeting, also whether they are a client or a prospect.
