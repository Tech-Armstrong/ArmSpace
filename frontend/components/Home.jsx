"use client";
import { Brand, ThemeToggle } from "./Brand";
import Icon from "./Icon";
import { formatDate, istWall } from "@/lib/utils";

/** Shown right after sign-in: pick the Meetings workspace (Granola) or the EOD workspace (email reports). */
export default function Home({ userId, granola, showTracker, showWorkbench, onPick, onSwitchUser, onPreviewDashboard }) {
  const first = userId.split("@")[0].split(/[._-]/)[0];
  const name = first ? first.charAt(0).toUpperCase() + first.slice(1) : "";
  return (
    <div className="signin home">
      <ThemeToggle className="theme-corner" />
      <div className="signin-inner home-inner">
        <Brand />
        <p className="welcome-date home-date">{formatDate(istWall(), { weekday: "long", day: "numeric", month: "long" })}</p>
        <h1>{name ? `Hi ${name}, what are you working on?` : "What are you working on?"}</h1>
        <div className={`home-grid${showTracker && showWorkbench ? " has-4" : showTracker || showWorkbench ? " has-3" : ""}`}>
          <button type="button" className="home-card" onClick={() => onPick("meetings")}>
            <span className="home-card-icon"><Icon name="calendar" /></span>
            <span className="home-card-label">Meetings</span>
            <span className="home-card-hint">
              Summaries, action items and full transcripts from your Granola meetings.
            </span>
            <span className={`home-card-status${granola?.connected ? " is-ok" : ""}`}>
              {granola?.connected ? <><Icon name="check" /><span>Granola connected</span></> : "Connect Granola to start"}
            </span>
          </button>
          <button type="button" className="home-card" onClick={() => onPick("eod")}>
            <span className="home-card-icon"><Icon name="mail" /></span>
            <span className="home-card-label">EOD</span>
            <span className="home-card-hint">
              Your end-of-day report from today’s emails, plus email summaries, leave and holidays.
            </span>
            <span className="home-card-status is-ok"><Icon name="check" /><span>Gmail connected</span></span>
          </button>
          {showTracker && (
          <button type="button" className="home-card" onClick={() => onPick("tracker")}>
            <span className="home-card-icon"><Icon name="grid" /></span>
            <span className="home-card-label">Client Tracker</span>
            <span className="home-card-hint">
              Follow-ups, quarterly reviews, reminders, meetings and references for every client.
            </span>
            <span className="home-card-status is-ok"><Icon name="check" /><span>Saved to your account</span></span>
          </button>
          )}
          {showWorkbench && (
          <button type="button" className="home-card" onClick={() => onPick("workbench")}>
            <span className="home-card-icon"><Icon name="flow" /></span>
            <span className="home-card-label">Workbench</span>
            <span className="home-card-hint">
              Your Claude Code projects as a live map and a board: start dates, status and recent sessions.
            </span>
            <span className="home-card-status is-ok"><Icon name="check" /><span>From your Claude Code</span></span>
          </button>
          )}
        </div>
        {onPreviewDashboard && (
          <p className="home-foot">
            <button type="button" className="link" onClick={onPreviewDashboard}>Preview the CEO dashboard</button>
          </p>
        )}
        <p className="home-foot">
          Signed in as <strong>{userId}</strong> · <button type="button" className="link" onClick={onSwitchUser}>Switch account</button>
        </p>
      </div>
    </div>
  );
}
