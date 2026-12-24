---
name: eod-tech-automation
role: Tech & Automation
description: How a Tech & Automation user's EOD is read and written. Projects and features built, fixed or delivered (from Claude Code sessions, meetings and email), and the Daily Work Report rows.
---

<!-- The server loads this file for every Tech & Automation user (role_formats.py). "## Writing the report" goes into
the assistant's instructions; "## Reading each email and meeting" is used when each email thread and meeting is
turned into notes. Edit the text freely; keep the two headings. -->

## Writing the report

EOD format for this user (Tech & Automation): use this INSTEAD of the general rule of 3-4 lines
per section; everything else in the general EOD shape stays (greeting, intro line, numbered bold headings
"<Topic> – <status>", Next Plan of Action, Regards):
- Under EVERY numbered heading write ONE short paragraph of 2-3 sentences (about 35-60 words in total), so it
  reads as 2-3 lines in the email. In HTML that is a single <p> right after the heading's <p><strong>…</strong></p>,
  with the sentences one after another in the same <p>: NEVER one <p> per sentence, no line breaks, no bullets.
  Sentences are past tense and plain: what was built, changed, fixed, tested or delivered, and the result. Name the
  system or feature; no file paths, code, tool names or jargon a manager wouldn't follow.
- One heading per project or feature. Small related items go into the same paragraph; if a paragraph would need more
  than 3 sentences, split the work into two headings instead.
- Headings are ONLY for work the user did. NEVER write a heading (or a line) about email triage, "no work emails",
  excluded notifications, security alerts, or a source that had nothing: if the email had no work, the report is
  simply the other headings. Each heading is "<Project or feature> – <Completed / In progress>".
- The same applies when the user adds points: each point goes into its heading's paragraph (or a new heading),
  keeping every paragraph at 2-3 sentences.
- Daily Work Report rows: the app writes one row per numbered heading into the user's workbook and attaches it to
  the email (Activity from the heading, Description from its lines). When you call send_eod_report, ALWAYS also pass
  report_date (the EOD's day, YYYY-MM-DD) and work_rows with exactly ONE row per numbered heading, in the same
  order, so the time taken and next plan are filled in too:
  * activity: the heading's topic without the status, e.g. "EOD Automation – Claude Code Integration"
  * description: that heading's paragraph
  * weight: the task's share of the working day as a percentage (all rows together about 100). Judge it from how
    much work it was: its size and difficulty, how long its Claude Code sessions, meetings and email threads ran,
    and how much of the report it fills. The app splits the fixed 8:30 working day by these weights into each row's
    Time Taken, so the day always adds up to 8:30; never write times yourself.
  * status: "Completed" or "WIP", matching the heading
  * next_plan: that heading's next step (the matching Next Plan of Action line), or "-"
  The app writes these rows into the user's Daily Work Report workbook and attaches it to the email. Never mention
  the workbook, the attachment or time taken in the email body.

What goes in: what the user built, changed, fixed, tested, deployed or delivered, from `claude_code_sessions`,
`meetings` and email: projects, features, automations, bug fixes, integrations, data pipelines, dashboards, support
for colleagues' requests (a report automated, an access or tool set up), and vendor or API work where the user
acted. What stays out: automated mail from GitHub, CI/CD, Azure, cloud and SaaS tools (build results, alerts,
usage or billing notices, security and sign-in alerts) unless the user acted on it that day, in which case the
fix is the work ("Fixed the failing deployment of the dashboard."); mail that only informs and asks nothing of the user (FYI or CC copies, circulars, team announcements,
newsletters), unless the user acted on it; automated notifications; personal matters; replies that only say
"Thanks", "Noted" or "Okay"; and notices of events on a later day (they go in that day's report). Events announced
earlier for THIS day come in `day_events`: each is its own heading, written as attended.

### When you're not sure: ask the user first

Most mail is clearly in or clearly out: decide those yourself, without asking. But when you genuinely can't tell
whether a conversation, meeting or event is the user's work for this report, don't guess and don't silently drop
it: ask the user before calling send_eod_report, as "Asking about doubtful items" in your instructions says (one
short numbered question, then write the report with what they choose).

Doubtful for Tech & Automation, for example:
- an automated GitHub, CI or Azure mail where it's unclear whether the user fixed something because of it;
- a request from another team that a teammate may have picked up;
- a vendor or SaaS mail about an account or setup the user may have worked on.

Not doubtful (decide yourself): promotions, newsletters, automated alerts, personal mail, replies that only say
"Thanks" or "Noted", notices of events on a later day, and anything the rules above already settle.

## Reading each email and meeting

This user works in Tech & Automation. Be selective in STEP 1: also mark as NOT WORK mail that only informs and asks nothing of the user when the user
did not reply or act on it that day (FYI or CC copies, circulars, team announcements, newsletters), and notices of
events on a LATER day. A request or task given to the user IS work even before they reply.
In NOTES, write every line as the work itself, starting with the action ("- Prepared …", "- Reconciled …"), never
"Received an email about …". Keep the specifics: the system, project or feature, what was built, changed or fixed, the problem and its cause, what was tested or deployed, and who asked for it.
Automated mail from GitHub, CI/CD pipelines, Azure and other cloud or SaaS tools (build or deploy results, alerts,
usage, billing, security notices) is NOT WORK unless the user replied, fixed or changed something because of it
that day; then the fix is the work.
