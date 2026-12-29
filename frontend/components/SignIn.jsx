"use client";
import { useEffect, useState } from "react";

import { Brand, ThemeToggle } from "./Brand";
import Icon from "./Icon";
import Loader from "./Loader";
import { rememberMe, setRememberMe } from "@/lib/utils";

export const ROLES = ["Relationship Manager", "Back Office", "Human Resources", "Tech & Automation", "Research & Analytics", "Intern", "Sales", "Accounts"];

/**
 * Sign-in in up to five steps:
 *   "email"   – email + role + "Do you have a reporting manager?" (their email goes in Cc on EOD reports); on the
 *               Tech & Automation team's shared login (e.g. techops@…) only their name instead
 *   "verify"  – Continue with Google (Composio's hosted sign-in); proves it's your mailbox
 *   "connect" – connect any remaining apps (e.g. Google Drive)
 *   "role"    – only for people who signed up before roles existed
 *   "manager" – only for people who signed up before the reporting-manager question existed
 */
export default function SignIn({
  step, email, role, roles, manager, eod, steps, busy, error, onEmail, onConnect, onRole, onManager, onBack,
  sharedLogins = [], sharedPeople = [], leaders = [], person = "", googleSignin = false,
}) {
  // a person on a shared login signs in to Google with the shared mailbox itself
  const mailbox = sharedMailbox(email, sharedLogins) || email;
  return (
    <div className="signin">
      <ThemeToggle className="theme-corner" />
      <div className="signin-inner">
        <Brand />
        {step === "email" && (
          <EmailStep
            initial={sharedMailbox(email, sharedLogins) || email} initialRole={role} initialManager={manager} roles={roles} eod={eod}
            sharedLogins={sharedLogins} sharedPeople={sharedPeople} leaders={leaders} initialPerson={person} busy={busy} error={error} onSubmit={onEmail}
          />
        )}
        {step === "verify" && <VerifyStep email={mailbox} google={googleSignin} busy={busy} error={error} onConnect={onConnect} onBack={onBack} />}
        {step === "connect" && (
          <ConnectStep email={email} steps={steps} busy={busy} error={error} onConnect={onConnect} onBack={onBack} />
        )}
        {step === "role" && <RoleStep email={email} roles={roles} busy={busy} error={error} onSubmit={onRole} onBack={onBack} />}
        {step === "manager" && (
          <ManagerStep email={email} eod={eod} busy={busy} error={error} onSubmit={onManager} onBack={onBack} />
        )}
        {step === "loading" && <Checking />}
      </div>
    </div>
  );
}

function RolePicker({ roles, value, onChange }) {
  return (
    <fieldset className="roles">
      <legend>Your role</legend>
      <div className="role-grid">
        {(roles?.length ? roles : ROLES).map((r) => (
          <label key={r} className={`role-option${value === r ? " is-selected" : ""}`}>
            <input type="radio" name="role" value={r} checked={value === r} onChange={() => onChange(r)} required />
            <span className="role-check" aria-hidden="true"><Icon name="check" /></span>
            <span>{r}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export const EMPTY_MANAGER = { has_manager: null, manager_email: "" };
const SHARED_ROLE = "Tech & Automation";
export const CEO_ROLE = "CEO";

/** techops+aishwarya@x.com -> techops@x.com when techops@x.com is a shared login (also the login itself), else null. */
export function sharedMailbox(email, sharedLogins) {
  const e = (email || "").trim().toLowerCase();
  const at = e.indexOf("@");
  if (at < 0) return null;
  const base = `${e.slice(0, at).split("+")[0]}${e.slice(at)}`;
  return sharedLogins?.includes(base) ? base : null;
}
/** A Tech & Automation teammate's own address (TECH_TEAM_EMAILS): no role or manager to ask for. */
export const isTeamEmail = (email, sharedPeople) => Boolean(sharedPeople?.includes((email || "").trim().toLowerCase()));
const looksLikeEmail = (v) => /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v.trim());

/** True once the manager question is fully answered (No, or Yes + a valid email). */
export function managerReady(m) {
  return m.has_manager === false || (m.has_manager === true && looksLikeEmail(m.manager_email || ""));
}

/** "Do you have a reporting manager?" Yes / No, then their email when Yes. */
export function ManagerPicker({ value, onChange, eod, idPrefix = "mgr" }) {
  const set = (patch) => onChange({ ...value, ...patch });
  return (
    <fieldset className="roles manager">
      <legend>Do you have a reporting manager?</legend>
      <div className="role-grid manager-grid">
        {[[true, "Yes"], [false, "No"]].map(([v, label]) => (
          <label key={label} className={`role-option${value.has_manager === v ? " is-selected" : ""}`}>
            <input
              type="radio" name={`${idPrefix}-has`} checked={value.has_manager === v} onChange={() => set({ has_manager: v })}
              required
            />
            <span className="role-check" aria-hidden="true"><Icon name="check" /></span>
            <span>{label}</span>
          </label>
        ))}
      </div>
      {value.has_manager === true && (
        <div className="manager-email">
          <label htmlFor={`${idPrefix}-email`}>Your reporting manager’s email</label>
          <input
            id={`${idPrefix}-email`} type="email" spellCheck={false} placeholder="manager@company.com" required
            value={value.manager_email || ""} onChange={(e) => set({ manager_email: e.target.value })}
          />
        </div>
      )}
      <p className="field-help">
        Your EOD reports go to {value.has_manager === true ? "your manager and " : ""}
        {eod?.to?.length ? eod.to.join(" and ") : "the EOD team"}
        {eod?.cc?.length ? `, with ${eod.cc.join(" and ")} in Cc.` : "."}
      </p>
    </fieldset>
  );
}

function EmailStep({ initial, initialRole, initialManager, initialPerson, sharedLogins, sharedPeople, leaders, roles, eod, busy, error, onSubmit }) {
  const [value, setValue] = useState(initial || "");
  const [role, setRole] = useState(initialRole || "");
  const [manager, setManager] = useState(initialManager || EMPTY_MANAGER);
  const [person, setPerson] = useState(initialPerson || "");
  const [remember, setRemember] = useState(true); // ticked by default; this device's last choice once mounted
  useEffect(() => { setRemember(rememberMe()); }, []);
  const shared = Boolean(sharedMailbox(value, sharedLogins)); // the team's shared login: just their name
  const member = !shared && isTeamEmail(value, sharedPeople); // a teammate's own address: nothing else to ask
  const leader = !shared && !member && isTeamEmail(value, leaders); // the CEO: straight to the dashboard
  const ready = shared ? Boolean(person.trim()) : member || leader || (Boolean(role) && managerReady(manager));
  return (
    <>
      <h1>Your meetings and inbox, in one space.</h1>
      <p className="signin-lede">
        Meeting summaries, client folders and a detailed end-of-day report written from your day’s emails and
        meetings. Nothing is sent or changed without your approval.
      </p>
      <form
        className="signin-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (!value.trim() || !ready) return;
          if (shared) onSubmit(value.trim(), SHARED_ROLE, { has_manager: false, manager_email: "" }, person.trim());
          else if (member) onSubmit(value.trim(), SHARED_ROLE, { has_manager: false, manager_email: "" });
          else if (leader) onSubmit(value.trim(), CEO_ROLE, { has_manager: false, manager_email: "" });
          else onSubmit(value.trim(), role, manager);
        }}
      >
        <label htmlFor="userId">Work email</label>
        <input
          id="userId"
          type="email"
          autoComplete="email"
          spellCheck={false}
          placeholder="you@company.com"
          required
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <p className="field-help">The Gmail or Google Workspace address you want summarized.</p>
        {shared ? (
          <div className="shared-name">
            <label htmlFor="person">Your name</label>
            <input id="person" type="text" autoComplete="name" placeholder="e.g. Aishwarya" required autoFocus
              value={person} onChange={(e) => setPerson(e.target.value)} maxLength={80} />
            <p className="field-help">
              This is the Tech &amp; Automation team’s shared login. Your name keeps your EODs, Claude Code work and
              Workbench lists apart from your teammates’. Type it the same way each time.
            </p>
          </div>
        ) : leader ? (
          <p className="field-help">You’ll go straight to your dashboard of the team’s updates.</p>
        ) : member ? (
          <p className="field-help">Tech &amp; Automation. You can also sign in with the team’s shared login and your name.</p>
        ) : (
          <>
            <RolePicker roles={roles} value={role} onChange={setRole} />
            <ManagerPicker value={manager} onChange={setManager} eod={eod} />
          </>
        )}
        <label className="remember-me">
          <input type="checkbox" checked={remember} onChange={(e) => { setRemember(e.target.checked); setRememberMe(e.target.checked); }} />
          <span>Remember me on this device</span>
        </label>
        <button className="btn btn-primary btn-lg" type="submit" disabled={busy || !ready}>
          {busy ? "Checking…" : "Continue"}
        </button>
        <p className="form-error" role="alert">{error}</p>
      </form>
    </>
  );
}

function RoleStep({ email, roles, busy, error, onSubmit, onBack }) {
  const [role, setRole] = useState("");
  return (
    <>
      <h1>What’s your role?</h1>
      <p className="signin-lede">
        Signed in as <strong>{email}</strong>. Pick your role once; EOD remembers it.
      </p>
      <form className="signin-form" onSubmit={(e) => { e.preventDefault(); if (role) onSubmit(role); }}>
        <RolePicker roles={roles} value={role} onChange={setRole} />
        <button className="btn btn-primary btn-lg" type="submit" disabled={busy || !role}>
          {busy ? "Saving…" : "Continue"}
        </button>
        <p className="form-error" role="alert">{error}</p>
        <button className="link" type="button" onClick={onBack}>Sign out</button>
      </form>
    </>
  );
}

function ManagerStep({ email, eod, busy, error, onSubmit, onBack }) {
  const [manager, setManager] = useState(EMPTY_MANAGER);
  return (
    <>
      <h1>Who gets your EOD?</h1>
      <p className="signin-lede">
        Signed in as <strong>{email}</strong>. One quick question so your EOD reports reach the right people.
      </p>
      <form className="signin-form" onSubmit={(e) => { e.preventDefault(); if (managerReady(manager)) onSubmit(manager); }}>
        <ManagerPicker value={manager} onChange={setManager} eod={eod} idPrefix="mgr-step" />
        <button className="btn btn-primary btn-lg" type="submit" disabled={busy || !managerReady(manager)}>
          {busy ? "Saving…" : "Continue"}
        </button>
        <p className="form-error" role="alert">{error}</p>
        <button className="link" type="button" onClick={onBack}>Sign out</button>
      </form>
    </>
  );
}

function VerifyStep({ email, google, busy, error, onConnect, onBack }) {
  return (
    <>
      <h1>Confirm it’s you.</h1>
      {google ? (
        <p className="signin-lede">
          Sign in with Google as <strong>{email}</strong>. Google only tells ArmSpace your name and email address,
          to confirm the address is yours. You’ll connect your mailbox in the next step.
        </p>
      ) : (
        <p className="signin-lede">
          Sign in with Google as <strong>{email}</strong>. This connects your mailbox through Composio, our secure
          connection service, and confirms the address is yours.
        </p>
      )}
      <div className="signin-form">
        <button className="btn btn-primary btn-lg" type="button" disabled={busy} onClick={() => onConnect("gmail")}>
          <Icon name="mail" />
          <span>{busy ? "Opening Google…" : google ? "Sign in with Google" : "Continue with Google"}</span>
        </button>
        <ul className="signin-points">
          <li>You’ll come straight back here when you’re done.</li>
          {!google && <li>EOD can read your email to summarize it. It never sends anything without your OK.</li>}
          <li>This device stays signed in for 90 days.</li>
        </ul>
        <p className="form-error" role="alert">{error}</p>
        <button className="link" type="button" onClick={onBack}>Use a different email</button>
      </div>
    </>
  );
}

function ConnectStep({ email, steps, busy, error, onConnect, onBack }) {
  const remaining = steps.filter((s) => !s.connected).length;
  return (
    <>
      <h1>{remaining ? "One more step." : "All set."}</h1>
      <p className="signin-lede">
        Signed in as <strong>{email}</strong>. Connect the apps EOD can work with.
      </p>
      <div className="signin-form">
        <ul className="connect-list">
          {steps.map((s) => (
            <li key={s.slug} className="connect-row">
              <span className="connect-name">{s.name}</span>
              {s.connected ? (
                <span className="connect-done"><Icon name="check" /><span>Connected</span></span>
              ) : (
                <button className="btn btn-primary btn-sm" type="button" disabled={busy} onClick={() => onConnect(s.slug)}>
                  Connect
                </button>
              )}
            </li>
          ))}
        </ul>
        <p className="form-error" role="alert">{error}</p>
        <button className="link" type="button" onClick={onBack}>Sign out</button>
      </div>
    </>
  );
}

/** "Checking your sign-in…", with a progress note when the server is slow (e.g. it has just started). */
function Checking() {
  const [secs, setSecs] = useState(0);
  useEffect(() => {
    const start = Date.now();
    const t = setInterval(() => setSecs(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => clearInterval(t);
  }, []);
  const note = secs >= 20 ? "Still connecting. The server is waking up; this only happens after it restarts."
    : secs >= 5 ? "Connecting to your Gmail and apps…" : "";
  return (
    <div className="signin-wait" role="status" aria-live="polite">
      <Loader label="Checking your sign-in…" className="is-start" />
      {note && <p className="field-help">{note}</p>}
    </div>
  );
}
