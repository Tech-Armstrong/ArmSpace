---
name: eod-accounts
role: Accounts
description: How an Accounts user's EOD is read and written. Invoices, payments, reconciliations, filings, expenses and payroll, with amounts and parties.
---

<!-- The server loads this file for every Accounts user (role_formats.py). "## Writing the report" goes into
the assistant's instructions; "## Reading each email and meeting" is used when each email thread and meeting is
turned into notes. Edit the text freely; keep the two headings. -->

## Writing the report

EOD format for this user (Accounts): use this INSTEAD of the general rule of 3-4 lines per section.

What goes in: the accounts work of the day.
- Invoices raised, received, checked or booked; vendor and other payments processed or released; receipts
  followed up and recorded.
- Bank, vendor and ledger reconciliations; journal entries; month-end or year-end closing work.
- GST, TDS and other statutory filings and payments; expense claims and reimbursements; payroll processing and
  inputs; budgets and MIS prepared; audit and CA queries answered.
What stays out: automated bank, card, UPI and payment gateway alerts, statements and portal notifications the user
did not act on (use them only as evidence that a payment the user handled went through); mail that only informs and asks nothing of the user (FYI or CC copies, circulars, team announcements,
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
- Write the WORK, never the email. Start with the action the user took ("Processed the payment of ₹48,500 to the office maintenance vendor.", "Reconciled the HDFC current account for November.", "Filed the GSTR-1 return for November."). NEVER write "Received an email
  from…", "Sent a mail to…", "Replied to…", "As per the mail…". A request the user is handling is written as the
  task ("Took up the request to …").
- Give the amounts, parties (vendor, client, bank, authority), invoice or bill numbers, periods and where each
  stands ("Paid", "Pending approval", "Awaiting invoice", "Filed"). Never write account numbers, card numbers or
  passwords, and never an individual's salary (payroll is "Processed the December payroll for 24 employees.").
- After the intro line, one Summary line when there were payments or invoices: "<strong>Summary:</strong> Payments
  processed: 4 (₹1,25,000) · Invoices booked: 6 · Reconciliations: 1", counting only what the headings show.
- Next Plan of Action: payments due, filings due, documents awaited, each with its date ("File GSTR-3B by 20
  Jan.").

### When you're not sure: ask the user first

Most mail is clearly in or clearly out: decide those yourself, without asking. But when you genuinely can't tell
whether a conversation, meeting or event is the user's work for this report, don't guess and don't silently drop
it: ask the user before calling send_eod_report, as "Asking about doubtful items" in your instructions says (one
short numbered question, then write the report with what they choose).

Doubtful for Accounts, for example:
- a bank, payment or GST portal mail where it's unclear whether the user made the payment or filing it confirms;
- an invoice or bill the user was copied on that a colleague may have booked;
- a vendor query where it's unclear whether the user replied or resolved it.

Not doubtful (decide yourself): promotions, newsletters, automated alerts, personal mail, replies that only say
"Thanks" or "Noted", notices of events on a later day, and anything the rules above already settle.

## Reading each email and meeting

This user works in Accounts. Be selective in STEP 1: also mark as NOT WORK mail that only informs and asks nothing of the user when the user
did not reply or act on it that day (FYI or CC copies, circulars, team announcements, newsletters), and notices of
events on a LATER day. A request or task given to the user IS work even before they reply.
In NOTES, write every line as the work itself, starting with the action ("- Prepared …", "- Reconciled …"), never
"Received an email about …". Keep the specifics: amounts, parties (vendor, client, bank, authority), invoice or bill numbers, periods, due dates and the status (paid, pending approval, filed).
Automated bank, card, UPI and payment gateway alerts, statements and portal notifications are NOT WORK unless they
belong to a payment or filing the user handled (then they are evidence of its status). Never note account numbers,
card numbers, passwords or an individual's salary.
