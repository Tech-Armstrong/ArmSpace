"use client";
import { useEffect, useRef, useState } from "react";

import Icon from "./Icon";
import { autoGrow } from "@/lib/utils";

/** Replies that read like an email or report draft get the "More to say?" option. */
export function looksLikeDraft(text) {
  const head = text.trim().split("\n").slice(0, 3).join("\n");
  const greeting = /^\s*(\*\*)?(hi|hello|hey|dear|good (morning|afternoon|evening))\b/im.test(head);
  const signoff = /\n\s*(thanks|thank you|regards|best|best regards|warm regards|kind regards|cheers|sincerely)\b[^\n]{0,40}(\n|$)/i
    .test(text);
  const subject = /^\s*(\*\*)?subject\s*:/im.test(head);
  return subject || (greeting && signoff);
}

const POINT_RULES =
  "- Each task below has an activity type, a name and what was done; some also have a client, who assigned it, " +
  "times, a status and a next step. Use all of it; don't drop any task or detail.\n" +
  "- Put each task into the numbered section it belongs to, or start a new numbered section with a bold heading if " +
  "it is a different topic. Do NOT collect them in a separate \"Additional tasks\" or \"Other updates\" section.\n" +
  "- Every section needs at least 3-4 full lines of detail (one specific sentence per line), for the existing " +
  "sections and the new ones.\n" +
  "- No colleagues' names, email addresses or times in the body. Client names, schemes, folios and amounts stay " +
  "wherever my EOD format lists clients.\n" +
  "- If a task has times or a duration, keep them exactly as given wherever my EOD format records time.\n" +
  "- Use only facts from the draft and my tasks; don't invent numbers, names or outcomes.\n";

function listPoints(points) {
  return points.map((p, i) => `${i + 1}. ${p.trim().replace(/\s*\n\s*/g, " ")}`).join("\n");
}

/** Decline message for the EOD approval card: the assistant rewrites the report with these tasks and asks again. */
export function buildEodFeedback(points) {
  return (
    "Not yet: add these tasks to the EOD report before sending. Rewrite the whole report.\n" + POINT_RULES +
    "- Keep the same subject, greeting and sign-off. Then call send_eod_report again with the updated report.\n\n" +
    "My tasks:\n" + listPoints(points)
  );
}

/** Builds the request that turns the user's tasks into a detailed, updated email. */
export function buildUpdateRequest(points) {
  return (
    "Rewrite the email you just drafted as one complete, updated EOD that includes the tasks below.\n" + POINT_RULES +
    "- Keep the same subject, greeting and sign-off. Reply with only the full updated email.\n\nMy tasks:\n" +
    listPoints(points)
  );
}

/* ---------- activity types per role: [prompt, ...[chip label, sentence]] ---------- */

const OTHER = ["What did you work on?"];

const ACTIVITIES = {
  Intern: {
    "Quarterly report": ["What did you review or update in the report?",
      ["Fund returns", "I compared fund returns with their peer groups."],
      ["Asset allocation", "I checked the asset allocation."],
      ["Quartile rankings", "I updated the quartile rankings."]],
    "Portfolio analysis": ["Which holdings or changes did you analyse?",
      ["Holdings", "I reviewed the current holdings."],
      ["Overlap", "I checked for overlap between funds."],
      ["Risk", "I reviewed the portfolio’s risk exposure."]],
    "Data verification": ["What did you check, and did you find any differences?",
      ["Transactions", "I checked the purchases and redemptions against the statement."],
      ["SIPs", "I verified the SIP entries."],
      ["Balances", "I reconciled the opening and closing balances."]],
    "Mutual fund research": ["Which funds did you compare and what stood out?",
      ["Performance", "I compared the funds’ returns over the same period."],
      ["Costs", "I compared expense ratios."],
      ["Holdings", "I reviewed the top holdings of each fund."]],
    "RIA & compliance": ["Which requirements did you research or document?",
      ["Registration", "I reviewed the registration process."],
      ["Documents", "I listed the documents required for the application."],
      ["Fees", "I checked the fee structure."]],
    "Meeting": ["Who attended and what did you discuss or decide?",
      ["Discussion", "I summarised the main points of the discussion."],
      ["Actions", "I recorded the agreed next steps."],
      ["Notes", "I shared the meeting notes with the team."]],
    "Report preparation": ["What did the report cover and who received it?",
      ["Draft", "I prepared the first draft of the report."],
      ["Review", "I checked the figures against the source documents."],
      ["Shared", "I shared the report with the team."]],
    "Market research": ["Which market developments did you cover?",
      ["Indices", "I reviewed the major indices."],
      ["Sectors", "I compared sector returns."],
      ["Market note", "I prepared a brief market update."]],
    "Training & learning": ["What did you learn or practise?",
      ["Session", "I attended a training session."],
      ["Notes", "I summarised what I learned."],
      ["Practice", "I worked through practical examples."]],
    "Other": OTHER,
  },
  "Relationship Manager": {
    "Client meeting": ["Which client did you meet and what did you discuss?",
      ["Review", "I reviewed the client’s portfolio with them."],
      ["Goals", "I discussed the client’s goals and time horizon."],
      ["Decisions", "I recorded what the client decided."]],
    "Client call": ["What did the client ask and how did you respond?",
      ["Query", "I answered the client’s query."],
      ["Update", "I updated the client on their portfolio."],
      ["Follow-up", "I noted the points that need a follow-up."]],
    "Portfolio review": ["Which portfolio did you review and what did you recommend?",
      ["Performance", "I compared the funds’ returns with their benchmarks."],
      ["Rebalancing", "I checked whether the asset allocation needs rebalancing."],
      ["Underperformers", "I listed the funds that are underperforming."]],
    "New investment / SIP": ["What was invested, in which scheme, and for whom?",
      ["Lumpsum", "I processed a lumpsum investment."],
      ["SIP", "I set up a new SIP."],
      ["Documents", "I collected the KYC and application documents."]],
    "Redemption / switch": ["What was redeemed or switched, and why?",
      ["Redemption", "I processed a redemption request."],
      ["Switch", "I processed a switch between schemes."],
      ["Tax impact", "I explained the tax impact to the client."]],
    "Proposal / presentation": ["What did the proposal recommend?",
      ["Prepared", "I prepared an investment proposal."],
      ["Presented", "I presented the proposal to the client."],
      ["Revised", "I revised the proposal after the client’s feedback."]],
    "Follow-up emails": ["Whom did you follow up with, and about what?",
      ["Pending documents", "I followed up on pending documents."],
      ["Pending decisions", "I followed up on pending investment decisions."],
      ["Replies", "I replied to client emails."]],
    "Prospecting / lead": ["Who is the lead and what is the next step?",
      ["New lead", "I spoke with a new prospect."],
      ["Requirement", "I understood the prospect’s requirements."],
      ["Meeting set", "I scheduled a meeting with the prospect."]],
    "Internal meeting": ["What was discussed or decided?",
      ["Discussion", "I summarised the main points of the discussion."],
      ["Actions", "I recorded the agreed next steps."]],
    "Other": OTHER,
  },
  "Back Office": {
    "Transaction processing": ["Which transactions did you process?",
      ["Purchases", "I processed purchase transactions."],
      ["Redemptions", "I processed redemption requests."],
      ["Switches", "I processed switch requests."]],
    "SIP / STP / SWP setup": ["Which mandates did you set up or change?",
      ["Registered", "I registered new SIP mandates."],
      ["Modified", "I processed SIP modifications."],
      ["Cancelled", "I processed SIP cancellations."]],
    "KYC & onboarding": ["Which clients did you onboard or update?",
      ["KYC", "I completed KYC checks."],
      ["Account opening", "I opened new client accounts."],
      ["Modifications", "I updated client details such as bank, nominee or address."]],
    "Reconciliation": ["What did you reconcile and did anything differ?",
      ["Transactions", "I reconciled transactions with the RTA statement."],
      ["Brokerage", "I reconciled the brokerage received."],
      ["Mismatches", "I listed the mismatches to resolve."]],
    "Client service request": ["What did the client request and what did you do?",
      ["Statements", "I sent account statements to the client."],
      ["Query", "I resolved the client’s query."],
      ["Escalated", "I escalated the request to the AMC or RTA."]],
    "AMC / RTA coordination": ["Which AMC or RTA did you follow up with, and about what?",
      ["Follow-up", "I followed up on pending requests."],
      ["Rejections", "I resolved rejected transactions."]],
    "Documentation & filing": ["Which documents did you prepare or file?",
      ["Scanned", "I scanned and filed the documents."],
      ["Checked", "I checked the forms for completeness."]],
    "Reports": ["Which report did you prepare and for whom?",
      ["MIS", "I prepared the MIS report."],
      ["AUM", "I updated the AUM report."]],
    "Other": OTHER,
  },
  "Research & Analytics": {
    "Fund research": ["Which funds did you analyse and what stood out?",
      ["Returns", "I compared trailing and rolling returns."],
      ["Risk", "I compared risk ratios such as standard deviation and Sharpe."],
      ["Holdings", "I reviewed the portfolio holdings."]],
    "Portfolio analysis": ["Which portfolio did you analyse and what did you find?",
      ["Allocation", "I analysed the asset allocation."],
      ["Overlap", "I checked overlap between funds."],
      ["Recommendation", "I prepared recommendations for changes."]],
    "Market research": ["Which market developments did you cover?",
      ["Indices", "I reviewed the major indices."],
      ["Sectors", "I compared sector performance."],
      ["Macro", "I reviewed macroeconomic data."]],
    "Factsheet / report": ["Which report or factsheet did you prepare?",
      ["Draft", "I prepared the first draft."],
      ["Data checked", "I checked the figures against the source data."],
      ["Shared", "I shared the report with the team."]],
    "Data & models": ["Which data or model did you work on?",
      ["Data updated", "I updated the dataset."],
      ["Model", "I updated the analysis model."],
      ["Checked", "I validated the outputs."]],
    "Meeting": ["What was discussed or decided?",
      ["Discussion", "I summarised the main points of the discussion."],
      ["Actions", "I recorded the agreed next steps."]],
    "Other": OTHER,
  },
  "Tech & Automation": {
    "Development": ["What did you build or change?",
      ["Feature", "I built a new feature."],
      ["Change", "I changed an existing feature."],
      ["Tested", "I tested the change."]],
    "Bug fix": ["What was broken and how did you fix it?",
      ["Cause", "I found the cause of the issue."],
      ["Fixed", "I fixed the issue."],
      ["Verified", "I verified the fix."]],
    "Automation": ["Which process did you automate?",
      ["Script", "I wrote a script to automate the process."],
      ["Scheduled", "I scheduled the job to run automatically."]],
    "Deployment": ["What did you deploy, and where?",
      ["Deployed", "I deployed the changes."],
      ["Checked", "I checked the live system after deploying."]],
    "Data / integration": ["Which data or integration did you work on?",
      ["Imported", "I imported the data."],
      ["Connected", "I connected the integration."]],
    "Support": ["Who needed help and what did you do?",
      ["Resolved", "I resolved the user’s issue."],
      ["Explained", "I explained how to use the tool."]],
    "Meeting": ["What was discussed or decided?",
      ["Discussion", "I summarised the main points of the discussion."],
      ["Actions", "I recorded the agreed next steps."]],
    "Other": OTHER,
  },
  "Human Resources": {
    "Recruitment": ["Which role did you hire for and what did you do?",
      ["Screening", "I screened resumes."],
      ["Interviews", "I scheduled and conducted interviews."],
      ["Offer", "I prepared an offer letter."]],
    "Onboarding": ["Who joined and what did you set up?",
      ["Documents", "I collected joining documents."],
      ["Induction", "I conducted the induction."]],
    "Payroll & attendance": ["What did you process?",
      ["Attendance", "I checked attendance and leave records."],
      ["Payroll", "I prepared the payroll inputs."]],
    "Policy & compliance": ["Which policy did you work on?",
      ["Drafted", "I drafted the policy."],
      ["Shared", "I shared the policy with the team."]],
    "Employee engagement": ["What activity did you plan or run?",
      ["Planned", "I planned the activity."],
      ["Feedback", "I collected feedback from the team."]],
    "Other": OTHER,
  },
  Sales: {
    "Prospecting": ["Who did you reach out to?",
      ["Calls", "I called new prospects."],
      ["Leads", "I added new leads to the list."]],
    "Client meeting": ["Whom did you meet and what was the outcome?",
      ["Pitched", "I presented our services."],
      ["Requirements", "I understood the client’s requirements."]],
    "Proposal": ["What did the proposal cover?",
      ["Prepared", "I prepared the proposal."],
      ["Sent", "I sent the proposal to the client."]],
    "Follow-up": ["Whom did you follow up with?",
      ["Calls", "I followed up by phone."],
      ["Emails", "I followed up by email."]],
    "Other": OTHER,
  },
  Accounts: {
    "Bookkeeping": ["Which entries did you record?",
      ["Entries", "I recorded the day’s entries."],
      ["Vouchers", "I checked the vouchers."]],
    "Invoicing & payments": ["Which invoices or payments did you process?",
      ["Invoices", "I raised invoices."],
      ["Payments", "I processed vendor payments."]],
    "Reconciliation": ["What did you reconcile and did anything differ?",
      ["Bank", "I reconciled the bank statement."],
      ["Mismatches", "I listed the mismatches to resolve."]],
    "Tax & compliance": ["Which filing or check did you work on?",
      ["GST", "I prepared the GST data."],
      ["TDS", "I checked TDS deductions."]],
    "Reports": ["Which report did you prepare?",
      ["MIS", "I prepared the MIS report."]],
    "Other": OTHER,
  },
};

const GENERAL = {
  "Client work": ["What did you do for the client?"],
  "Report preparation": ["What did the report cover and who received it?",
    ["Draft", "I prepared the first draft of the report."],
    ["Shared", "I shared the report with the team."]],
  "Meeting": ["What was discussed or decided?",
    ["Discussion", "I summarised the main points of the discussion."],
    ["Actions", "I recorded the agreed next steps."]],
  "Research": ["What did you research and what did you find?"],
  "Other": OTHER,
};

const STATUSES = ["Completed", "In Progress", "Under Review", "Pending", "Awaiting Response", "On Hold"];
const MAX_TASKS = 5;

const blank = (start = "") => ({ type: "", name: "", client: "", rm: "", desc: "", start, end: "", status: "Completed", next: "" });
const minutes = (t) => (/^\d\d:\d\d$/.test(t || "") ? +t.slice(0, 2) * 60 + +t.slice(3) : NaN);
const span = (t) => minutes(t.end) - minutes(t.start);
const hours = (m) => (m > 0 ? [Math.floor(m / 60) ? `${Math.floor(m / 60)}h` : "", m % 60 ? `${m % 60}m` : ""].filter(Boolean).join(" ") : "");
const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
const withDot = (s) => (s && !/[.?!…]$/.test(s) ? s + "." : s);

/** One task as a single detailed line for the assistant. */
function describe(t) {
  const who = [clean(t.client) && `client: ${clean(t.client)}`, clean(t.rm) && `assigned by: ${clean(t.rm)}`].filter(Boolean);
  const parts = [`${t.type} – ${clean(t.name)}${who.length ? ` (${who.join("; ")})` : ""}.`, `What I did: ${withDot(clean(t.desc))}`];
  if (span(t) > 0) parts.push(`Time: ${t.start}–${t.end} (${hours(span(t))}).`);
  parts.push(`Status: ${t.status}.`);
  if (clean(t.next)) parts.push(`Next step: ${withDot(clean(t.next))}`);
  return parts.join(" ");
}

function problems(t) {
  const out = {};
  if (!t.type) out.type = "Choose an activity type.";
  if (!clean(t.name)) out.name = "Enter a task name.";
  if (!clean(t.desc)) out.desc = "Describe the work you did.";
  if ((t.start || t.end) && !(span(t) > 0)) out.end = "Enter both times, with the end after the start.";
  return out;
}

/**
 * "Add tasks" under a draft or on the EOD card: up to five tasks, each with an activity type for your role, what you
 * did, times and status. The assistant then rewrites the email with all of it in detail.
 */
export default function AddMore({
  busy, onSubmit, role = "", label = "More to say? Add tasks", submitLabel = "Update email", startOpen = false,
  onCancel,
}) {
  const activities = ACTIVITIES[role] || GENERAL;
  const [open, setOpen] = useState(startOpen);
  const [tasks, setTasks] = useState([blank()]);
  const [current, setCurrent] = useState(0);
  const [showIssues, setShowIssues] = useState(false);
  const descRef = useRef(null);
  const typeRef = useRef(null);

  const t = tasks[current];
  const issues = tasks.map(problems);
  const mine = issues[current];
  const [prompt, ...chips] = activities[t.type] || OTHER;

  useEffect(() => { if (descRef.current) autoGrow(descRef.current, 260); }, [t.desc, current, open]);
  useEffect(() => { if (open) typeRef.current?.focus(); }, [open, current]);

  const set = (k, v) => setTasks((all) => all.map((x, i) => (i === current ? { ...x, [k]: v } : x)));

  function addTask() {
    if (tasks.length >= MAX_TASKS) return;
    if (Object.keys(mine).length) { setShowIssues(true); return; }
    setTasks((all) => [...all, blank(t.end)]);
    setCurrent(tasks.length);
    setShowIssues(false);
  }

  function removeTask() {
    if (tasks.length === 1) setTasks([blank()]);
    else setTasks((all) => all.filter((_, i) => i !== current));
    setCurrent((c) => Math.max(0, Math.min(c, tasks.length - 2)));
  }

  function addChip(text) {
    const value = `${withDot(t.desc.trim())} ${text}`.trim();
    set("desc", value);
    descRef.current?.focus();
  }

  function close() {
    setOpen(false);
    setTasks([blank()]);
    setCurrent(0);
    setShowIssues(false);
  }

  function submit() {
    if (busy) return;
    const bad = issues.findIndex((x) => Object.keys(x).length);
    if (bad >= 0) { setShowIssues(true); setCurrent(bad); return; }
    onSubmit(tasks.map(describe));
    close();
  }

  if (!open) {
    return (
      <button type="button" className="more-trigger" disabled={busy} onClick={() => setOpen(true)}>
        <Icon name="plus" />
        <span>{label}</span>
      </button>
    );
  }

  const shown = showIssues ? mine : (mine.end && t.start && t.end ? { end: mine.end } : {});
  const total = tasks.reduce((a, x) => a + (span(x) > 0 ? span(x) : 0), 0);

  return (
    <section className="more tf" aria-label="Add tasks to this email">
      <header className="more-head">
        <h3>Add tasks</h3>
        <p>Fill in what else you worked on today, up to {MAX_TASKS} tasks. I’ll put each one in the right section and write it up in detail.</p>
      </header>

      <div className="tf-tabs" role="tablist" aria-label="Tasks">
        {tasks.map((x, i) => (
          <button
            key={i}
            type="button"
            role="tab"
            aria-selected={i === current}
            className={`tf-tab${showIssues && Object.keys(issues[i]).length ? " is-bad" : ""}`}
            onClick={() => setCurrent(i)}
          >
            <span className="tf-num">{i + 1}</span>
            <span className="tf-tab-text">
              <strong>{clean(x.name) || x.type || "New task"}</strong>
              <small>{span(x) > 0 ? `${x.start}–${x.end} · ${hours(span(x))}` : x.status}</small>
            </span>
          </button>
        ))}
        {tasks.length < MAX_TASKS && (
          <button type="button" className="tf-tab tf-add" onClick={addTask}>
            <Icon name="plus" />
            <span>Add task</span>
          </button>
        )}
      </div>

      <div className="tf-card">
        <div className="tf-card-head">
          <h4>Task {current + 1} of {tasks.length}</h4>
          <button type="button" className="link tf-remove" onClick={removeTask}>
            <Icon name="trash" />
            <span>{tasks.length === 1 ? "Clear task" : "Remove task"}</span>
          </button>
        </div>

        <div className="tf-grid">
          <label className="tf-field">
            <span>Activity type</span>
            <select ref={typeRef} value={t.type} aria-invalid={Boolean(shown.type)} onChange={(e) => set("type", e.target.value)}>
              <option value="">Choose an activity</option>
              {Object.keys(activities).map((a) => <option key={a} value={a}>{a}</option>)}
            </select>
          </label>
          <label className="tf-field">
            <span>Task name</span>
            <input value={t.name} maxLength={150} aria-invalid={Boolean(shown.name)} placeholder="e.g. Quarterly portfolio review"
              onChange={(e) => set("name", e.target.value)} />
          </label>
          <label className="tf-field">
            <span>Client <em>(optional)</em></span>
            <input value={t.client} maxLength={90} placeholder="Internal work" onChange={(e) => set("client", e.target.value)} />
          </label>
          <label className="tf-field">
            <span>Assigned by <em>(optional)</em></span>
            <input value={t.rm} maxLength={90} placeholder="Self-initiated" list="tf-assigners" onChange={(e) => set("rm", e.target.value)} />
            <datalist id="tf-assigners">
              {["Self-initiated", "Team lead", "Management", "Research team"].map((o) => <option key={o} value={o} />)}
            </datalist>
          </label>

          <div className="tf-field tf-full">
            <label htmlFor="tf-desc">{prompt}</label>
            <textarea id="tf-desc" ref={descRef} rows={3} maxLength={1200} value={t.desc} aria-invalid={Boolean(shown.desc)}
              placeholder="Describe the work in your own words." onChange={(e) => set("desc", e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submit(); } }} />
            {chips.length > 0 && (
              <div className="tf-chips">
                {chips.map(([lbl, text]) => {
                  const used = t.desc.includes(text);
                  return (
                    <button key={lbl} type="button" disabled={used} title={text} onClick={() => addChip(text)}>
                      <Icon name={used ? "check" : "plus"} />
                      <span>{lbl}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className="tf-times tf-full">
            <label className="tf-field">
              <span>Start time</span>
              <input type="time" value={t.start} onChange={(e) => set("start", e.target.value)} />
            </label>
            <label className="tf-field">
              <span>End time</span>
              <input type="time" value={t.end} aria-invalid={Boolean(shown.end)} onChange={(e) => set("end", e.target.value)} />
            </label>
            <div className="tf-field">
              <span>Time taken</span>
              <output className="tf-duration">{hours(span(t)) || "–"}</output>
            </div>
            <label className="tf-field">
              <span>Status</span>
              <select value={t.status} onChange={(e) => set("status", e.target.value)}>
                {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </label>
          </div>

          <label className="tf-field tf-full">
            <span>Next action / follow-up <em>(optional)</em></span>
            <input value={t.next} maxLength={450} placeholder="What needs to happen next?" onChange={(e) => set("next", e.target.value)} />
          </label>
        </div>

        {Object.keys(shown).length > 0 && (
          <p className="attach-error" role="alert">{Object.values(shown).join(" ")}</p>
        )}
      </div>

      <div className="more-actions">
        <button type="button" className="btn btn-primary" disabled={busy} onClick={submit}>
          {tasks.length > 1 ? `${submitLabel} with ${tasks.length} tasks` : submitLabel}
        </button>
        <button type="button" className="btn btn-quiet" onClick={() => { close(); onCancel?.(); }}>Cancel</button>
        <span className="more-hint">
          {tasks.length} task{tasks.length > 1 ? "s" : ""}{total ? ` · ${hours(total)} total` : ""} · <kbd>Ctrl</kbd>+<kbd>Enter</kbd> update
        </span>
      </div>
    </section>
  );
}
