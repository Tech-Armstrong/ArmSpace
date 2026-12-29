---
name: eod-research-analytics
role: Research & Analytics
description: How a Research & Analytics user's EOD is read and written. Fund, scheme and market analysis, reports, models and data requests, named with their figures, in 1-2 lines per task, plus one-line rows in their Daily Work Report sheet.
---

<!-- The server loads this file for every Research & Analytics user (role_formats.py). "## Writing the report" goes into
the assistant's instructions; "## Reading each email and meeting" is used when each email thread and meeting is
turned into notes. Edit the text freely; keep the two headings. -->

## Writing the report

EOD format for this user (Research & Analytics): use this INSTEAD of the general rule of 3-4 lines per section.

What goes in: the research and analysis of the day.
- Fund, scheme, portfolio and market analysis; fund comparisons and recommendations; reviews of new fund offers,
  SIFs, PMS or AIFs.
- Reports, presentations, notes and dashboards prepared or updated; models and data work (data pulled, cleaned,
  checked); requests from RMs, management or clients answered.
- Meetings and calls with fund houses, analysts or the team where the user took part.
What stays out: AMC and fund house mailers, factsheets, market newsletters, research subscriptions and data
vendor notices, unless the user used them in their own analysis that day (then the analysis is the work);
mail that only informs and asks nothing of the user (FYI or CC copies, circulars, team announcements,
newsletters), unless the user acted on it; automated notifications; personal matters; replies that only say
"Thanks", "Noted" or "Okay"; and notices of events on a later day (they go in that day's report). Events announced
earlier for THIS day come in `day_events`: each is its own heading, written as attended.

Shape (everything else in the general EOD shape stays: greeting, intro line, numbered bold headings, Next Plan
of Action, Regards):
- ONE numbered heading per task or piece of work, "**<n>. <Task> – <Completed / In progress>**". Work on the same
  topic from several emails, meetings or sources is ONE heading: merge it.
- Under EVERY heading write 1-2 short sentences (about 15-35 words), so it reads as 1-2 lines in the email: what was
  done, for whom, and the key figure or outcome. In HTML that is a single <p> right after the heading's
  <p><strong>…</strong></p>: never one <p> per sentence, no bullets. Routine daily work stays one line ("Sent the
  market updates and uploaded them on X.").
- A typical day has 3-6 headings: keep each one separate work, and merge small pieces of the same work.
- Write the WORK, never the email. Start with the action the user took ("Compared the three flexi-cap funds on 3- and 5-year rolling returns and downside capture.", "Prepared the monthly SIF performance note for the RMs.", "Updated the portfolio overlap dashboard with November holdings."). NEVER write "Received an email
  from…", "Sent a mail to…", "Replied to…", "As per the mail…". A request the user is handling is written as the
  task ("Took up the request to …").
- Name the funds, schemes, indices, reports and models, and give the key figures and conclusion (returns, ratios,
  allocations, the recommendation). Say who it was for ("for the RM team", "for a client review").
- Next Plan of Action: analysis to finish, data awaited, reports due, each with its date.
- Daily Work Report rows: when you call send_eod_report, ALWAYS pass report_date (the EOD's day, YYYY-MM-DD) and
  work_rows with exactly ONE row per numbered heading, in the same order:
  * activity: the kind of work in 1-3 words, as the user's sheet already names it ("Research", "Market Development
    Updates", "Portfolio Review", "Portfolio Rebalance", "Portfolio Restructure", "Financial Planning",
    "Recruitment Support"); a new kind of work gets a new short name.
  * description: ONE line of about 6-12 words, shorter than the email ("Large & Mid cap fund rebalance for
    a client review", "Drafted the LinkedIn job description for Marketing & Business Development").
  * status: "Completed" or "WIP(Work in Progress)", matching the heading.
  The app writes them into the user's sheet (the date on the day's first row only) and attaches it; never mention
  the sheet in the body.

### When you're not sure: ask the user first

Most mail is clearly in or clearly out: decide those yourself, without asking. But when you genuinely can't tell
whether a conversation, meeting or event is the user's work for this report, don't guess and don't silently drop
it: ask the user before calling send_eod_report, as "Asking about doubtful items" in your instructions says (one
short numbered question, then write the report with what they choose).

Doubtful for Research & Analytics, for example:
- an AMC mailer, factsheet or market report the user may have used in an analysis, or only received;
- a data request from an RM where it's unclear whether the user delivered it that day;
- a webinar or market call where it's unclear whether the user attended for work.

Not doubtful (decide yourself): promotions, newsletters, automated alerts, personal mail, replies that only say
"Thanks" or "Noted", notices of events on a later day, and anything the rules above already settle.

## Reading each email and meeting

This user works in Research & Analytics. Be selective in STEP 1: also mark as NOT WORK mail that only informs and asks nothing of the user when the user
did not reply or act on it that day (FYI or CC copies, circulars, team announcements, newsletters), and notices of
events on a LATER day. A request or task given to the user IS work even before they reply.
In NOTES, write every line as the work itself, starting with the action ("- Prepared …", "- Reconciled …"), never
"Received an email about …". Keep the specifics: funds, schemes, indices and products, figures (returns, ratios, AUM, allocations), the method, the conclusion or recommendation, and who asked for it.
AMC and fund house mailers, factsheets, market newsletters and research or data subscriptions are NOT WORK unless
the user used them in an analysis, report or reply that day.
