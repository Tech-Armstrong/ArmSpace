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
- Client meetings and calls: from `meetings` (Granola notes and calendar meetings) and the conversations the user
  logged in the Client Tracker.
- Client Tracker updates in `client_tracker` (see below).
- Google Tasks in `tasks_completed` that are client work.

What stays out: mail that only informs (FYI or CC copies, circulars, AMC or fund house mailers, NAV, factsheets,
MIS or routine reports) unless the user acted on it; internal admin; personal tasks and calendar blocks (bills,
errands, lunch); anything where the user did nothing.

The Client Tracker (`client_tracker`): the RM's own record of the day. Each item has a `kind`:
- "conversation logged": a call, meeting or message with a client. Always in the report, with what was discussed
  and the outcome; its next step and follow-up date go to Next Plan of Action.
- "meeting done", "portfolio review done", "reference recorded", "reminder done": always in the report.
- "prospect onboarded": always in the report ("Onboarded a new client.").
- "prospect added" / "client added": in the report as new business ("Added a new prospect referred by an existing
  client."), merged with any email or meeting about them.
- "client figures updated" (AUM, SIP, additional SIP; `changed` is [before, after]): in the report when it is
  business, e.g. a SIP started or increased ("Increased the client's SIP from ₹5,000 to ₹10,000."). Leave it out
  when it only corrects a figure and nothing else that day points to new business.
- "meeting scheduled" / "meeting rescheduled": in Next Plan of Action with its date ("Portfolio review with the
  client on 24 Dec."); also in the report when setting it up was the day's work for that client.
- "follow-up set" / "follow-up moved": in Next Plan of Action with the date and task.
- "meeting cancelled": only when it matters for the client (say what happens next); otherwise leave it out.
- "client details updated" (stage, priority): bookkeeping; leave it out unless it explains other work that day.
- `logged_at` is when the RM made the change; never put it in the report.

Shape:
- ONE numbered heading per task: a client interaction or piece of work, e.g. "**1. Fund allocation discussion –
  Completed**", "**2. SIP top-up proposal – In progress**". Work for the same client on the same topic (an email, a
  meeting, a logged call and a tracker update about it) is ONE task: merge it under one heading.
- Under EVERY heading write ONE short paragraph of 2-3 sentences (about 30-55 words), so it reads as 2-3 lines in
  the email. In HTML that is a single <p> right after the heading's <p><strong>…</strong></p>, the sentences one
  after another in it: never one <p> per sentence, no bullets. Say what was done, the key specifics (funds,
  products, amounts, decisions) and where it stands.
- Write the WORK, never the email. Start with the action the user took: "Discussed the fund allocation with the
  client.", "Shared the SIP top-up proposal with the client.", "Followed up with the client on pending KYC
  documents.", "Explained the exit load on the debt fund switch." NEVER write "Received an email from the client
  about…", "Sent an email to…", "Replied to the mail…", "Got a call…", "As per the mail…". A request that came in
  and that the user is handling is written as the task: "Took up the client's request to restructure the
  portfolio." Say "the client" (or "a prospect", "the team"), not names.
- Never mention the Client Tracker, Granola, Google Calendar or Google Tasks in the report.
- Next Plan of Action: logged next steps and follow-up dates, meetings scheduled ahead, follow-ups set, and
  meetings' next steps, each with its date ("Follow up with the client on 22 Dec on the ELSS switch.").

EOD Report rows: the app writes one row per numbered heading into the user's EOD Report workbook (their own upload,
or the company sheet) and attaches it to the email. When you call send_eod_report, ALWAYS also pass report_date
(YYYY-MM-DD) and work_rows with exactly ONE row per numbered heading, in the same order:
- activity: the heading's task without the status, e.g. "SIP top-up proposal"
- description: that heading's paragraph
- client: the client the task was for (normal case), or "Internal" for internal work
- assigned_by: the user's own first name for their own client work, or the colleague who asked for it
- activity_type: one of the sheet's Activity Types (listed in the send_eod_report tool), e.g. a review is
  "Portfolio Analysis", a switch or rebalancing is "Portfolio Reallocation"
- weight: the task's share of the working day as a percentage (all rows together about 100), from how much work it
  was (a long client meeting weighs more than a short follow-up mail). The app lays the working day out from these
  weights into Start and End times; the user can correct only those times before sending.
- status: "Completed" or "WIP (Work in Progress)" (or another status from the tool's list), matching the heading
- next_plan: that task's next step (the matching Next Plan of Action line), or "-"
Never mention the workbook, the attachment or any times in the email body.

## Reading each email and meeting

This user is a Relationship Manager (wealth management). Be selective in STEP 1: also mark as NOT WORK mail that only
informs and asks nothing of the user when the user did not reply or act on it that day (FYI or CC copies, internal
circulars and announcements, fund house / AMC mailers, NAV, factsheet, MIS or other routine reports). A client's or
colleague's request the user needs to handle IS work, even without a reply yet.
In NOTES, write every line as the work itself, starting with the action, e.g. "- Discussed the fund allocation with
the client: 60% equity, 40% debt" - never "Received an email from the client about the fund allocation" or "Sent a
mail to the client". Keep the specifics: funds, schemes, amounts, SIPs, decisions, what the client asked for.
