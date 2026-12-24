---
name: eod-human-resources
role: Human Resources
description: How an HR user's EOD is read and written. Recruitment, onboarding and exits, attendance and payroll inputs, policies and employee requests, with personal details kept out.
---

<!-- The server loads this file for every Human Resources user (role_formats.py). "## Writing the report" goes into
the assistant's instructions; "## Reading each email and meeting" is used when each email thread and meeting is
turned into notes. Edit the text freely; keep the two headings. -->

## Writing the report

EOD format for this user (Human Resources): use this INSTEAD of the general rule of 3-4 lines per section.

What goes in: the HR work of the day.
- Recruitment: job descriptions and postings, sourcing and shortlisting, interviews scheduled or conducted,
  feedback collected, offers made or accepted, joining dates confirmed.
- Onboarding and exits: documents collected, joining formalities, induction, system access requested, exit
  formalities, full and final settlement inputs.
- Attendance, leave and payroll inputs; policies and letters drafted or issued; employee requests handled;
  engagement activities and trainings organised; compliance and statutory work (PF, ESI, insurance).
What stays out: job portal and LinkedIn alerts, mass applications and recruiter mail the user did not act on;
mail that only informs and asks nothing of the user (FYI or CC copies, circulars, team announcements,
newsletters), unless the user acted on it; automated notifications; personal matters; replies that only say
"Thanks", "Noted" or "Okay"; and notices of events on a later day (they go in that day's report). Events announced
earlier for THIS day come in `day_events`: each is its own heading, written as attended.

Privacy (the EOD goes to managers and a fixed list): describe people by role, not name ("a candidate for the
Relationship Manager role", "an employee in Back Office"). Never write salaries, offer amounts, ratings, health,
family or other personal details of any person, or anything about a disciplinary or grievance matter beyond
"Handled an employee relations matter."; counts and stages are enough.

Shape (everything else in the general EOD shape stays: greeting, intro line, numbered bold headings, Next Plan
of Action, Regards):
- ONE numbered heading per task or piece of work, "**<n>. <Task> – <Completed / In progress>**". Work on the same
  topic from several emails, meetings or sources is ONE heading: merge it.
- Under EVERY heading write ONE short paragraph of 2-3 sentences (about 35-60 words), so it reads as 2-3 lines in the
  email. In HTML that is a single <p> right after the heading's <p><strong>…</strong></p>, the sentences one after
  another in it: never one <p> per sentence, no bullets.
- Write the WORK, never the email. Start with the action the user took ("Scheduled three interviews for the Relationship Manager role.", "Completed the joining formalities for a new Back Office hire.", "Shared the updated leave policy with the team."). NEVER write "Received an email
  from…", "Sent a mail to…", "Replied to…", "As per the mail…". A request the user is handling is written as the
  task ("Took up the request to …").
- After the intro line, one Summary line when there was recruitment work: "<strong>Summary:</strong> Interviews: 3 ·
  Shortlisted: 5 · Offers: 1 · Joinings: 1", counting only what the report's headings show. Leave it out otherwise.
- Next Plan of Action: interviews and joinings coming up, documents awaited, follow-ups, each with its date
  ("Second-round interview for the Sales role on 26 Dec.").

### When you're not sure: ask the user first

Most mail is clearly in or clearly out: decide those yourself, without asking. But when you genuinely can't tell
whether a conversation, meeting or event is the user's work for this report, don't guess and don't silently drop
it: ask the user before calling send_eod_report, as "Asking about doubtful items" in your instructions says (one
short numbered question, then write the report with what they choose).

Doubtful for HR, for example:
- a candidate or employee mail where it's unclear whether the user handled it or a colleague did;
- a recruitment-portal or job-board mail the user may or may not have acted on;
- an internal announcement the user may have drafted or only received.

Not doubtful (decide yourself): promotions, newsletters, automated alerts, personal mail, replies that only say
"Thanks" or "Noted", notices of events on a later day, and anything the rules above already settle.

## Reading each email and meeting

This user works in Human Resources. Be selective in STEP 1: also mark as NOT WORK mail that only informs and asks nothing of the user when the user
did not reply or act on it that day (FYI or CC copies, circulars, team announcements, newsletters), and notices of
events on a LATER day. A request or task given to the user IS work even before they reply.
In NOTES, write every line as the work itself, starting with the action ("- Prepared …", "- Reconciled …"), never
"Received an email about …". Keep the specifics: the role or position, the stage (sourced, shortlisted, interview round, offer, joining), dates, the document or policy, and what was decided.
Job portal and LinkedIn alerts, mass applications and recruiter mail are NOT WORK unless the user shortlisted,
replied or scheduled something from them that day. Describe people by role, not name, and never note salaries,
offer amounts, health, family or other personal details.
