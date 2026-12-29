"use client";
/**
 * Google Meet in the Meetings tab, straight from Google's Meet API (backend/google_meet.py).
 *
 * MeetDay:       under a day's Granola meetings: "Connect Google Meet", or that day's Meet calls.
 * MeetFiles:     on a Meet call's meeting page (MeetingView): its recording and transcript document in Drive.
 * A call itself opens in MeetingView, with notes written from its Meet transcript (meeting_notes.py).
 */
import { useEffect, useState } from "react";

import Icon from "./Icon";
import Loader from "./Loader";
import { api } from "@/lib/api";
import { clockTime, istWall, storage } from "@/lib/utils";

const span = (start, end) => {
  if (!start) return "";
  const s = clockTime(istWall(start));
  return end ? `${s}–${clockTime(istWall(end))}` : `${s}, still going`;
};

/** "Connect Google Meet" (also used in the call view when the access is gone). */
function ConnectMeet({ lede }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function connect() {
    setBusy(true);
    setError("");
    try {
      const { redirect_url } = await api.meetConnect();
      storage.set("returnMode", "meetings"); // come back to Meetings after Google
      window.location.assign(redirect_url);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }
  return (
    <div className="meet-connect">
      <span className="meet-connect-icon"><Icon name="calendar" /></span>
      <div>
        <strong>Connect Google Meet</strong>
        <p>{lede || "See your Meet calls here: who joined, recordings, and the transcript when one was made. ArmSpace only reads them."}</p>
        {error && <p className="meet-error">{error}</p>}
      </div>
      <button className="btn btn-primary btn-sm" type="button" disabled={busy} onClick={connect}>
        {busy ? "Opening Google…" : "Connect"}
      </button>
    </div>
  );
}

const TX_HELP = {
  live: "The call is still going. Its transcript is ready a few minutes after it ends.",
  ready: "Google made a transcript: open the call for notes written from it.",
  making: "Google is still writing the transcript. Refresh in a few minutes.",
  none: "Nobody turned on transcripts in this call (Activities → Transcripts in Meet), so there's nothing to write notes from.",
};

export function MeetDay({ iso, onOpen }) {
  const [status, setStatus] = useState(null); // { available, connected, google_email }
  const [state, setState] = useState({ loading: false, error: "", calls: [] });
  const [reload, setReload] = useState(0); // Refresh: ask Google again (a call that just ended, a transcript now ready)

  useEffect(() => {
    let live = true;
    api.meetStatus().then((s) => live && setStatus(s)).catch(() => live && setStatus({ available: false }));
    return () => { live = false; };
  }, []);

  useEffect(() => {
    if (!status?.connected) return undefined;
    let live = true;
    setState({ loading: true, error: "", calls: [] });
    api.meetCallsOfDay(iso)
      .then((r) => live && setState({ loading: false, error: "", calls: r.calls || [] }))
      .catch((e) => {
        if (!live) return;
        if (e.status === 409) setStatus((s) => ({ ...s, connected: false }));
        setState({ loading: false, error: e.message, calls: [] });
      });
    return () => { live = false; };
  }, [iso, status?.connected, reload]);

  if (!status?.available) return null; // Google isn't set up on this server
  return (
    <section className="meet-day" aria-label="Google Meet">
      <div className="meet-day-head">
        <h2 className="meet-day-title">Google Meet</h2>
        {status.connected && (
          <span className="meet-day-actions">
          <button type="button" className="link meet-muted" disabled={state.loading} onClick={() => setReload((n) => n + 1)}>Refresh</button>
          <button type="button" className="link meet-muted" title={status.google_email ? `Connected as ${status.google_email}` : undefined}
            onClick={async () => {
              if (!window.confirm("Disconnect Google Meet? ArmSpace will stop reading your Meet calls.")) return;
              try { await api.meetDisconnect(); setStatus((s) => ({ ...s, connected: false })); } catch (e) { setState((x) => ({ ...x, error: e.message })); }
            }}>Disconnect</button>
          </span>
        )}
      </div>
      {!status.connected ? <ConnectMeet /> : (
        <>
          {state.loading && <Loader inline label="Reading Google Meet…" />}
          {state.error && <div className="mtg-error">{state.error}</div>}
          {!state.loading && !state.error && !state.calls.length && <p className="mtg-empty">No Google Meet calls on this day.</p>}
          <ul className="mtg-list">
            {state.calls.map((c) => (
              <li key={c.id}>
                <button type="button" className="mtg-card is-meet" onClick={() => onOpen(c)}>
                  <span className="mtg-card-time">{span(c.start, c.end)}</span>
                  <span className="mtg-card-title">{c.title}</span>
                  <span className="mtg-card-people">
                    {c.people?.length > 0 && `${c.people.length} joined · `}
                    <span className={`meet-tx is-${c.live ? "live" : c.transcript}`} title={TX_HELP[c.live ? "live" : c.transcript]}>
                      {c.live ? "On now" : { ready: "Transcript", making: "Transcript coming", none: "No transcript" }[c.transcript]}
                    </span>
                  </span>
                  <Icon name="arrow" />
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

/** A Meet call's recording and transcript document in Drive, on its meeting page (nothing when there are none). */
export function MeetFiles({ id }) {
  const [files, setFiles] = useState(null);
  useEffect(() => {
    let live = true;
    api.meetFiles(id).then((f) => live && setFiles(f)).catch(() => live && setFiles(null));
    return () => { live = false; };
  }, [id]);
  if (!files || (!files.recordings.length && !files.transcript_docs.length)) return null;
  return (
    <section className="mtg-card-box meet-files-box">
      <h3>Google Meet files</h3>
      <ul className="meet-files">
        {files.recordings.map((u, i) => (
          <li key={u}><a href={u} target="_blank" rel="noreferrer"><Icon name="eye" />Recording{files.recordings.length > 1 ? ` ${i + 1}` : ""}</a></li>
        ))}
        {files.transcript_docs.map((u) => (
          <li key={u}><a href={u} target="_blank" rel="noreferrer"><Icon name="note" />Transcript in Google Docs</a></li>
        ))}
      </ul>
    </section>
  );
}
