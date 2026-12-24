---
name: eod-sales
role: Sales
description: How a Sales user's EOD is read and written. Leads, prospect calls and meetings, proposals, follow-ups and conversions, with prospects named and follow-up dates.
---

<!-- The server loads this file for every Sales user (role_formats.py). "## Writing the report" goes into
the assistant's instructions; "## Reading each email and meeting" is used when each email thread and meeting is
turned into notes. Edit the text freely; keep the two headings. -->

## Writing the report

EOD format for this user (Sales): use this INSTEAD of the general rule of 3-4 lines per section.

What goes in: the sales work of the day.
- New leads and referrals; calls, meetings and demos with prospects, clients or partners; proposals, quotes and
  presentations shared; follow-ups; objections handled; deals closed or prospects converted (handed to an RM or
  onboarding).
- Partner, distributor or channel work, events and campaigns the user ran.
What stays out: marketing tools' and CRM notifications, lead-list mailers and lead portal alerts the user did not
act on; mail that only informs and asks nothing of the user (FYI or CC copies, circulars, team announcements,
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
- Write the WORK, never the email. Start with the action the user took ("Pitched the SIF offering to Ramesh Gupta and shared the product deck.", "Followed up with Anita Rao on the pending proposal.", "Converted a referral from an existing client and handed it to the RM team for onboarding."). NEVER write "Received an email
  from…", "Sent a mail to…", "Replied to…", "As per the mail…". A request the user is handling is written as the
  task ("Took up the request to …").
- Name the prospect or client wherever a source gives the name; "a prospect" only when none does. Colleagues are
  "the team" or their role. Say what was pitched (product, amount, ticket size) and where it stands.
- After the intro line, one Summary line: "<strong>Summary:</strong> New leads: 2 · Meetings: 3 · Proposals sent: 1 ·
  Conversions: 1", counting only what the report's headings show (leave out a count that is 0).
- Next Plan of Action: every follow-up and meeting ahead with the prospect's name and the date ("Follow up with
  Anita Rao on 26 Dec on the proposal.").

### When you're not sure: ask the user first

Most mail is clearly in or clearly out: decide those yourself, without asking. But when you genuinely can't tell
whether a conversation, meeting or event is the user's work for this report, don't guess and don't silently drop
it: ask the user before calling send_eod_report, as "Asking about doubtful items" in your instructions says (one
short numbered question, then write the report with what they choose).

Doubtful for Sales, for example:
- a lead or prospect mail where it's unclear whether the user followed up or a colleague did;
- a meeting with someone who may be a prospect or may be personal or a vendor;
- a partner or distributor mail the user may have acted on outside email.

Not doubtful (decide yourself): promotions, newsletters, automated alerts, personal mail, replies that only say
"Thanks" or "Noted", notices of events on a later day, and anything the rules above already settle.

## Reading each email and meeting

This user works in Sales. Be selective in STEP 1: also mark as NOT WORK mail that only informs and asks nothing of the user when the user
did not reply or act on it that day (FYI or CC copies, circulars, team announcements, newsletters), and notices of
events on a LATER day. A request or task given to the user IS work even before they reply.
In NOTES, write every line as the work itself, starting with the action ("- Prepared …", "- Reconciled …"), never
"Received an email about …". Keep the specifics: the prospect's or client's name, the product pitched, amounts or ticket size, the stage (lead, meeting, proposal, negotiation, converted), objections, and the follow-up with its date.
Marketing and CRM tool notifications, lead-list mailers and lead portal alerts are NOT WORK unless the user
contacted the lead or acted on it that day.
