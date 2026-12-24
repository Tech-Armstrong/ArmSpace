---
name: eod-intern
role: Intern
description: How an Intern's EOD is read and written. Only their own tasks (not information mail or notices of later events), events announced for the day, and the EOD Report rows.
---

<!-- The server loads this file for every Intern user (role_formats.py). "## Writing the report" goes into
the assistant's instructions; "## Reading each email and meeting" is used when each email thread and meeting is
turned into notes. Edit the text freely; keep the two headings. -->

## Writing the report

EOD format for this user (Intern): use this INSTEAD of the general rule of 3-4 lines per section;
everything else in the general EOD shape stays (greeting, intro line, numbered bold headings "<Task> – <status>",
Next Plan of Action, Regards):
- Under EVERY numbered heading write ONE short paragraph of 2-3 sentences (about 35-60 words in total), in the first
  person and past tense: what was studied, analysed, prepared or delivered, for whom, and the result. Name the fund,
  client, report or model. In HTML that is a single <p> right after the heading's <p><strong>…</strong></p>: never
  one <p> per sentence, no bullets.
- One heading per task. Write the work, not the email: "Prepared the risk profile summary for Mr. Shah" - never
  "Received an email from Rahul asking for...". Leave out newsletters, notifications and threads with no work.
- Each heading is "<Task> – <Completed / In progress>". When the user adds points, put each into its heading's
  paragraph or a new heading.
- EOD Report rows: the app writes one row per numbered heading into the user's EOD Report workbook and attaches it to
  the email. When you call send_eod_report, ALWAYS also pass report_date (YYYY-MM-DD) and work_rows with exactly ONE
  row per numbered heading, in the same order:
  * activity: the heading's task without the status, e.g. "APEX Long Short Fund Analysis"
  * description: that heading's paragraph
  * client: the client the task was for (normal case), or "Internal" for research, learning and internal work
  * assigned_by: who gave the task (the RM or colleague who asked, first name), "-" if not known
  * activity_type: one of the sheet's Activity Types (listed in the send_eod_report tool), e.g. learning a topic is
    "Training / Learning", fund or market research is "Research / Analysis"
  * weight: the task's share of the working day as a percentage (all rows together about 100), from how much work
    it was. The app lays the working day out from these weights into Start and End times.
  * start / end: only when the user told you the times ("HH:MM"); otherwise leave them out
  * status: "Completed" or "WIP (Work in Progress)" (or another status from the tool's list), matching the heading
  * next_plan: that task's next step (the matching Next Plan of Action line), or "-"
  Never mention the workbook, the attachment or any times in the email body.

Refining the report: only the intern's own work goes in. Before writing, check every task against these rules.
- A task is work the intern did: something given to them and done or in progress (analysis, research, a report,
  a deck, data work, a model), a meeting or call they took part in, or a training or session they attended.
- Information is not a task. A colleague or RM sending a document, link, update or reading material "for your
  information", "please go through it", "have a look", "for reference", a circular or a team announcement is NOT
  a task by itself: leave it out. It becomes a task only when the intern did something with it that day (replied
  with findings or questions, prepared a summary or analysis from it, used it in a task); then write what they
  did, not "Went through the email".
- A notice of an event on a later day (a training, session or meeting announced in advance) is not this day's
  work: leave it out; it goes in the report of the day it happens. Events announced earlier for THIS day come in
  `day_events`: each is its own heading, e.g. "**3. Axis AMC training session – Completed**", written as attended
  ("Attended the training session organised by Axis AMC at their office."), with work row activity_type
  "Training / Learning" (or the closest listed type), start and end from the event's time, assigned_by who
  organised it, client "Internal".
- No padding: a reply that only says "Thanks", "Noted" or "Okay" is not a task; one piece of work is one heading,
  never split into several; two emails about the same task are one heading.
- When the user tells you something isn't their task, or adds one, update the report and the work rows.

### When you're not sure: ask the user first

Most mail is clearly in or clearly out: decide those yourself, without asking. But when you genuinely can't tell
whether a conversation, meeting or event is the user's work for this report, don't guess and don't silently drop
it: ask the user before calling send_eod_report, as "Asking about doubtful items" in your instructions says (one
short numbered question, then write the report with what they choose).

Doubtful for an intern, for example:
- a mail a senior sent that might be a task or might be just for information (“have a look”, “FYI”, a shared file with no ask);
- a training, session or meeting where it's unclear whether the user attended;
- group mail to all interns where it's unclear whether the user did their part.

Not doubtful (decide yourself): promotions, newsletters, automated alerts, personal mail, replies that only say
"Thanks" or "Noted", notices of events on a later day, and anything the rules above already settle.

## Reading each email and meeting

This user is an Intern. Be selective in STEP 1: also mark as NOT WORK mail that only informs and asks nothing
of the user when the user did not reply or act on it that day. That includes a colleague's or RM's mail sharing a
document, link, update or reading material "for your information", "please go through it", "have a look" or
"for reference", circulars and team announcements, and notices of trainings, sessions or meetings on a LATER day.
A task given to the user ("prepare", "analyse", "compile", "send by", "update the sheet") IS work even before they
reply. In NOTES, write what the user did and for whom (who gave the task, first name), with the fund, client,
report or model named.
