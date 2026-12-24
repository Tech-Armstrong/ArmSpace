---
name: eod-research-analytics
role: Research & Analytics
description: How a Research & Analytics user's EOD is read and written. Fund, scheme and market analysis, reports, models and data requests, named with their figures.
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
- Under EVERY heading write ONE short paragraph of 2-3 sentences (about 35-60 words), so it reads as 2-3 lines in the
  email. In HTML that is a single <p> right after the heading's <p><strong>…</strong></p>, the sentences one after
  another in it: never one <p> per sentence, no bullets.
- Write the WORK, never the email. Start with the action the user took ("Compared the three flexi-cap funds on 3- and 5-year rolling returns and downside capture.", "Prepared the monthly SIF performance note for the RMs.", "Updated the portfolio overlap dashboard with November holdings."). NEVER write "Received an email
  from…", "Sent a mail to…", "Replied to…", "As per the mail…". A request the user is handling is written as the
  task ("Took up the request to …").
- Name the funds, schemes, indices, reports and models, and give the key figures and conclusion (returns, ratios,
  allocations, the recommendation). Say who it was for ("for the RM team", "for a client review").
- Next Plan of Action: analysis to finish, data awaited, reports due, each with its date.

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
