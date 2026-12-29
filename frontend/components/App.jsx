"use client";
import { useCallback, useEffect, useRef, useState } from "react";

import { buildUpdateRequest } from "./AddMore";
import Confirm from "./Confirm";
import Crew from "./Crew";
import CrewNotices from "./CrewNotices";
import Home from "./Home";
import Dashboard from "./Dashboard";
import Workbench from "./Workbench";
import Icon from "./Icon";
import MeetingView, { DayMeetings } from "./MeetingView";
import { Ask, MeetingsWelcome, Notice, Reply, Welcome, Working } from "./Messages";
import Rail from "./Rail";
import SignIn, { CEO_ROLE, EMPTY_MANAGER, ROLES } from "./SignIn";
import { api } from "@/lib/api";
import { autoGrow, clockTime, formatDate, fromIso, isoDate, istWall, storage, todayIso, uid } from "@/lib/utils";

const PAGE_MODES = new Set(["tracker", "workbench", "crew"]); // workspaces that are pages, not conversations
const DEFAULT_SUB = "India time · dates without a year mean this year";
const MEETINGS_SUB = "Your Granola meetings · India time";
// The "Write today's EOD" button: what the chat shows, and what the assistant receives.
const EOD_DISPLAY = "Write a detailed EOD report from today’s emails and meetings.";
const EOD_PROMPT =
  "Write an in-detail EOD report for today from both the emails I received and the emails I sent today, and the " +
  "meetings I attended today (read_day_emails returns both). Read every thread in full, including every earlier " +
  "message quoted or forwarded inside an email, and include every work meeting, so no important detail is left " +
  "out. Use my usual EOD format and send it to me for review with send_eod_report.";

function readStoredManager() {
  try { return { ...EMPTY_MANAGER, ...JSON.parse(storage.get("manager") || "{}") }; } catch { return EMPTY_MANAGER; }
}

export default function App() {
  // session
  const [userId, setUserId] = useState("");
  const [sessionId, setSessionId] = useState(null);
  const [signingIn, setSigningIn] = useState(false);
  const [signinError, setSigninError] = useState("");
  const [signinStep, setSigninStep] = useState("loading"); // loading | email | verify | connect | role
  const [steps, setSteps] = useState([]);
  const [role, setRole] = useState(() => storage.get("role") || "");
  const [onTeam, setOnTeam] = useState(false); // on the Tech & Automation team (Workbench), whatever the role
  const [roles, setRoles] = useState(ROLES);
  const [sharedLogins, setSharedLogins] = useState([]); // the team's shared logins (e.g. techops@…): name instead of role
  const [googleSignin, setGoogleSignin] = useState(false); // GOOGLE_CLIENT_ID set: sign in with Google itself, Gmail after
  const [dashPreview, setDashPreview] = useState(false); // DASHBOARD_PREVIEW: the team can look at the CEO dashboard
  const [previewing, setPreviewing] = useState(false);
  const [leaders, setLeaders] = useState([]); // the CEO's address(es): no role question, the dashboard instead
  const [sharedPeople, setSharedPeople] = useState([]); // teammates with their own address on the team login
  const [person, setPerson] = useState(() => storage.get("person") || ""); // their name on a shared login
  const [manager, setManager] = useState(readStoredManager); // { has_manager, manager_email }; Cc on EOD reports
  const [apps, setApps] = useState([]); // connected apps: [{ slug, name, connected, optional }]
  const [eod, setEod] = useState({ to: [], cc: [] }); // fixed EOD recipients (from the server); manager is added to To

  // workspace picked after sign-in: null (the Meetings / EOD chooser) | "meetings" | "eod"
  const [mode, setMode] = useState(null);
  const [upcoming, setUpcoming] = useState({ loading: false, meetings: null, sources: {}, error: "" });
  const [trackerOpened, setTrackerOpened] = useState(false); // keep the tracker page loaded once it has been opened
  const [pendingMode, setPendingMode] = useState(null); // workspace to reopen after connecting an app
  const [connecting, setConnecting] = useState(false);
  // Crew (people): which page is open, the summary for the Home strip and sidebar badges, the CEO's Crew page
  const [crewTab, setCrewTab] = useState("leave");
  const [crewInfo, setCrewInfo] = useState(null);
  const [ceoCrew, setCeoCrew] = useState(false);
  const opened = useRef(false); // a workspace has been opened once (the sign-in session goes to the first one)
  const [pendingEod, setPendingEod] = useState(false); // "Write today's EOD" on the dashboard: write it once EOD is open

  // conversation
  const [items, setItems] = useState([]); // { id, kind: "ask" | "reply" | "confirm" | "error", ... }
  const [busy, setBusy] = useState(false);
  const [topic, setTopic] = useState({ title: "New conversation", sub: DEFAULT_SUB });
  const [activeDay, setActiveDay] = useState(null);
  // Meetings tab: what the main pane shows instead of the chat: null (chat) | { kind: "day", iso } | { kind: "meeting", meeting }
  const [meetingPane, setMeetingPane] = useState(null);
  const [lastMeeting, setLastMeeting] = useState(null); // for "Back to meeting" after asking about it
  const [text, setText] = useState("");

  // panels
  const [railOpen, setRailOpen] = useState(false);
  const [toastMsg, setToastMsg] = useState("");
  const [leaveDays, setLeaveDays] = useState(() => new Set()); // YYYY-MM-DD strings
  const [holidays, setHolidays] = useState(() => new Map()); // YYYY-MM-DD -> name (company-wide)

  const sessionRef = useRef(null); // session of the conversation on screen
  const modeRef = useRef(null);
  // Each workspace keeps its own conversation: mode -> Promise<session_id>, and mode -> { items, topic, activeDay }.
  const sessions = useRef({});
  const views = useRef({});
  const busyRef = useRef(false);
  const threadRef = useRef(null);
  const inputRef = useRef(null);
  const toastTimer = useRef(0);

  const toast = useCallback((m) => {
    setToastMsg(m);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToastMsg(""), Math.max(2400, String(m).length * 55)); // longer messages stay longer
  }, []);

  const push = (item) => setItems((all) => [...all, { id: uid(), ...item }]);

  // ---------- sign in ----------
  /** Ask the server where this email stands and move to the matching step. Returns true when the app is ready. */
  const signIn = useCallback(async (email, { keepError = false, role: chosen, manager: mgr, person: who, patient = false } = {}) => {
    setSigningIn(true);
    if (!keepError) setSigninError("");
    try {
      const res = await api.startSession(email, chosen, mgr, who || storage.get("person") || "", patient);
      if (res.status === "choose_name") { // the shared login without a name: ask for it on the first screen
        setUserId(res.user_id);
        setSigninStep("email");
        return false;
      }
      setUserId(res.user_id);
      storage.set("userId", res.user_id);
      if (res.eod_to) setEod({ to: res.eod_to, cc: res.eod_cc || [] });
      if (res.status === "ready") {
        sessionRef.current = res.session_id;
        setSessionId(res.session_id);
        if (res.apps) setApps(res.apps);
        if (res.role) setRole(res.role);
        setOnTeam(Boolean(res.workbench));
        setManager({ has_manager: res.has_manager, manager_email: res.manager_email || "" });
        storage.remove("role"); // saved on the server now
        storage.remove("manager");
        return true;
      }
      if (res.status === "choose_role") {
        if (res.roles?.length) setRoles(res.roles);
        setSigninStep("role");
        return false;
      }
      if (res.status === "choose_manager") {
        setSigninStep("manager");
        return false;
      }
      setSteps(res.steps || []);
      setSigninStep(res.status === "sign_in" ? "verify" : "connect");
    } catch (e) {
      setSigninError(e.message);
      setSigninStep("email");
    } finally {
      setSigningIn(false);
    }
    return false;
  }, []);

  /** Optional apps (e.g. Granola) from the rail: same hosted sign-in, then back to the same workspace. */
  async function connectOptionalApp(toolkit) {
    setConnecting(true);
    try {
      const { redirect_url } = await api.connect(userId, toolkit, role, manager);
      if (mode) storage.set("returnMode", mode); // reopen this workspace when the sign-in sends us back
      window.location.assign(redirect_url);
    } catch (e) {
      setConnecting(false);
      toast(e.message);
    }
  }

  async function connectApp(toolkit) {
    setSigningIn(true);
    setSigninError("");
    try {
      // the role rides along and is saved once Google sign-in proves the email is theirs
      const { redirect_url } = await api.connect(userId, toolkit, role, manager);
      window.location.assign(redirect_url); // Composio's hosted sign-in; it sends the browser back to us
    } catch (e) {
      setSigninError(e.message);
      setSigningIn(false);
    }
  }

  // On load: read the result of a sign-in redirect, then resume with this device's account.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const err = params.get("auth_error");
    // Keep Next.js's own history state: replacing it with null makes Next's router try to sync, which throws
    // ("Router action dispatched before initialization") and leaves a blank page when it isn't ready yet.
    if (params.toString()) window.history.replaceState(window.history.state, "", window.location.pathname);
    const back = storage.get("returnMode"); // coming back from connecting an app (e.g. Granola)
    storage.remove("returnMode");
    if (["meetings", "eod", "tracker", "workbench"].includes(back)) setPendingMode(back);
    const typed = storage.get("userId") || "";
    const sharedMailboxOf = (e) => (e.split("@")[0].includes("+") ? e.replace(/\+[^@]*@/, "@") : e); // techops+name@ -> techops@
    const connected = params.get("connected");
    let signinMsg = "";
    if (err) {
      signinMsg = (
        {
          mismatch: `You signed in to Google as ${params.get("got") || "a different account"}, which doesn’t match ${(typed && sharedMailboxOf(typed)) || typed || "the email you entered"}. Sign in with the Google account for that address.`,
          expired: "That sign-in link expired. Please try again.",
          not_connected: "Google sign-in wasn’t completed. Please try again.",
          failed: "Something went wrong while signing you in. Please try again.",
          cancelled: "Google sign-in was cancelled. Try again when you’re ready.",
          unverified: "That Google account’s email address isn’t verified. Use your work Google account.",
          meet_scope: "Google Meet wasn’t connected: tick the Google Meet box on Google’s page so ArmSpace can read your calls.",
        }[err] || "Sign-in didn’t work. Please try again."
      );
      setSigninError(signinMsg);
    }
    (async () => {
      let me = null;
      try {
        const info = await api.me();
        me = info.user_id;
        if (info.roles?.length) setRoles(info.roles);
        if (info.shared_logins) setSharedLogins(info.shared_logins);
        if (info.shared_people) setSharedPeople(info.shared_people);
        if (info.leaders) setLeaders(info.leaders);
        setDashPreview(Boolean(info.dashboard_preview));
        setGoogleSignin(Boolean(info.google_signin));
        if (info.role) setRole(info.role);
        setOnTeam(Boolean(info.workbench));
        if (info.eod_to) setEod({ to: info.eod_to, cc: info.eod_cc || [] });
      } catch { /* server down: show the email step */ }
      const email = me || typed;
      setUserId(email);
      if (email && (me || err)) {
        const ready = await signIn(email, { keepError: Boolean(err), patient: Boolean(me) });
        // already signed in (e.g. back from connecting Google Meet): the sign-in page isn't shown, so say it here
        if (ready && signinMsg) toast(signinMsg);
        else if (ready && connected === "google_meet") toast("Google Meet connected.");
      } else setSigninStep("email");
    })();
  }, [signIn, toast]);

  async function switchUser() {
    try { await api.logout(); } catch { /* signed out locally anyway */ }
    storage.remove("userId");
    storage.remove("role");
    storage.remove("manager");
    storage.remove("person");
    storage.remove("returnMode");
    window.location.assign("/");
  }

  const freshTopic = (m) => ({ title: "New conversation", sub: m === "meetings" ? MEETINGS_SUB : DEFAULT_SUB });

  /** A new server session for workspace `m`, started in the background (the UI never waits for it). */
  function startSession(m) {
    const p = api.startSession(userId).then((res) => {
      if (res.status !== "ready") {
        window.location.assign("/");
        throw new Error("Please sign in again.");
      }
      return res.session_id;
    });
    p.catch(() => { if (sessions.current[m] === p) delete sessions.current[m]; }); // retried on the next send
    sessions.current[m] = p;
    return p;
  }

  /** Session of the workspace on screen; waits only if it is still starting. */
  async function currentSession() {
    const m = modeRef.current;
    const id = await (sessions.current[m] || startSession(m));
    if (modeRef.current === m) {
      sessionRef.current = id;
      setSessionId(id);
    }
    return id;
  }

  /** Open a workspace (from the chooser or the rail switch). Instant: each workspace keeps its conversation. */
  function openMode(next) {
    if (busyRef.current || next === modeRef.current) return;
    if (next === "tracker" && !isRM) return; // the Client Tracker is for Relationship Managers only
    if (next === "workbench" && !isTech) return; // the Workbench is for Tech & Automation only
    const prev = modeRef.current;
    const chat = !PAGE_MODES.has(next); // tracker and workbench are their own pages: no conversation, no session
    if (!prev && !opened.current) {
      // the session made at sign-in goes to the first chat workspace opened
      sessions.current[chat ? next : "eod"] = Promise.resolve(sessionRef.current);
    } else if (prev && !PAGE_MODES.has(prev)) {
      views.current[prev] = { items, topic, activeDay };
    }
    if (chat) {
      const view = views.current[next];
      setItems(view?.items || []);
      setTopic(view?.topic || freshTopic(next));
      setActiveDay(view?.activeDay || null);
      if (!sessions.current[next]) startSession(next);
    } else {
      if (next === "tracker") setTrackerOpened(true);
    }
    opened.current = true;
    modeRef.current = next;
    setMode(next);
    setRailOpen(false);
  }

  /** Back to the dashboard from any section; each conversation is kept for when its section opens again. */
  function goDashboard() {
    if (busyRef.current) return;
    const prev = modeRef.current;
    if (prev && !PAGE_MODES.has(prev)) views.current[prev] = { items, topic, activeDay };
    modeRef.current = null;
    setMode(null);
    setRailOpen(false);
  }

  function newChat() {
    if (busyRef.current) return;
    startSession(modeRef.current);
    setItems([]);
    setActiveDay(null);
    setMeetingPane(null);
    setLastMeeting(null);
    setTopic(freshTopic(modeRef.current));
    setRailOpen(false);
  }

  /** Crew: open it on a page (from the name at the bottom of the sidebar, the Home strip or a pop-up). */
  function openCrew(tab = "leave") {
    setCrewTab(tab);
    if (role === CEO_ROLE) { setCeoCrew(true); return; }
    if (modeRef.current !== "crew") openMode("crew");
    setRailOpen(false);
  }

  /** The dashboard's "Write today's EOD": open EOD, then write it once its session is there. */
  function writeEodFromDashboard() {
    openMode("eod");
    setPendingEod(true);
  }

  const loadCrewInfo = useCallback(() => {
    api.crewSummary().then(setCrewInfo).catch(() => {});
  }, []);
  useEffect(() => { if (sessionId) loadCrewInfo(); }, [sessionId, loadCrewInfo]);

  useEffect(() => {
    if (pendingEod && mode === "eod" && sessionId && !busyRef.current) {
      setPendingEod(false);
      writeEod();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingEod, mode, sessionId]);

  // Back from connecting an app: reopen that workspace once the session is ready.
  useEffect(() => {
    if (sessionId && pendingMode && !modeRef.current) {
      setPendingMode(null);
      openMode(pendingMode);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId, pendingMode]);

  // ---------- upcoming meetings (Meetings rail) ----------
  const loadUpcoming = useCallback(async (refresh = false) => {
    setUpcoming((u) => ({ ...u, loading: true, error: "" }));
    try {
      const res = await api.upcoming(refresh);
      setUpcoming({ loading: false, meetings: res.meetings, sources: res.sources || {}, error: "" });
    } catch (e) {
      setUpcoming((u) => ({ ...u, loading: false, error: e.message }));
    }
  }, []);

  // Fetched the first time the Meetings workspace opens (the server caches it for a few minutes).
  useEffect(() => {
    if (sessionId && mode === "meetings" && upcoming.meetings === null && !upcoming.loading) loadUpcoming();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId, mode]);

  /** Click on an upcoming meeting: a short prep brief from past Granola meetings and related emails. */
  function prepMeeting(m) {
    const start = istWall(m.start);
    const when = m.all_day
      ? formatDate(start, { weekday: "long", day: "numeric", month: "long" })
      : `${formatDate(start, { weekday: "long", day: "numeric", month: "long" })}, ${clockTime(start)}`;
    setTopic({ title: `Prep · ${m.title}`, sub: when });
    setActiveDay(null);
    setMeetingPane(null);
    setRailOpen(false);
    send(
      `Prepare me for my upcoming meeting "${m.title}" on ${when} (IST)` +
        (m.organizer ? `, organised by ${m.organizer}` : "") +
        `. Find the calendar invite email for it in Gmail to see who is attending and the agenda. Then look for my ` +
        `earlier Granola meetings with the same people or on the same topic, and recent emails about it. Give me: ` +
        `who's attending, the purpose/agenda, what was discussed and decided before, open action items, and points ` +
        `I should raise. Say clearly if you found no earlier meetings or emails.`,
      `Prepare me for "${m.title}" on ${when}.`,
    );
  }

  // ---------- client folders (Relationship Managers, Meetings rail) ----------
  const isRM = role === "Relationship Manager";
  const isTech = role === "Tech & Automation" || onTeam; // Workbench and Claude Code
  const [clientData, setClientData] = useState({ loading: false, data: null, error: "" });

  const loadClients = useCallback(async (refresh = false) => {
    setClientData((c) => ({ ...c, loading: true, error: "" }));
    try {
      setClientData({ loading: false, data: await api.clients(refresh), error: "" });
    } catch (e) {
      setClientData((c) => ({ ...c, loading: false, error: e.message }));
    }
  }, []);

  useEffect(() => {
    if (sessionId && isRM && mode === "meetings" && clientData.data === null && !clientData.loading) loadClients();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId, mode, isRM]);

  const statusWord = (c) => (c.status === "existing" ? "existing client" : "prospect");

  /** All meetings with one client: a running summary from Granola and the Upcoming list. */
  function summarizeClient(c) {
    setTopic({ title: c.name, sub: c.status === "existing" ? "Existing client" : "Prospect" });
    setActiveDay(null);
    setMeetingPane(null);
    setRailOpen(false);
    const list = c.meetings.map((m) => `- "${m.title}" on ${istWall(m.start).toLocaleString("en-IN")} IST` +
      `${m.kind === "upcoming" ? " (upcoming)" : ""}${m.granola_id ? ` [Granola meeting id ${m.granola_id}]` : ""}`);
    send(
      `Summarize my relationship with ${c.name} (${statusWord(c)}${c.family_id ? `, family ID ${c.family_id}` : ""}` +
        `${c.aum ? `, AUM ${c.aum}` : ""}) from these meetings:\n${list.join("\n")}\n\nUse my stored meeting history ` +
        `(meeting_history) for the past meetings, and Granola's notes only for meetings it doesn't have yet. Give me: what we discussed over time, decisions, open action items with ` +
        `owners, their concerns or interests, and what to do next${c.meetings.some((m) => m.kind === "upcoming")
          ? ", including how to prepare for the upcoming meeting" : ""}.`,
      `Summarize my meetings with ${c.name}.`,
    );
  }

  /** One past meeting from a client folder: Granola's notes and summary. */
  function openClientMeeting(c, m) {
    if (m.kind === "upcoming") { prepMeeting(m); return; }
    if (m.granola_id) { openMeeting({ granola_id: m.granola_id, title: m.title, start: m.start, people: m.people || [] }); return; }
    const d = istWall(m.start);
    setTopic({ title: m.title, sub: `${c.name} · ${formatDate(d, { day: "numeric", month: "long", year: "numeric" })}` });
    setActiveDay(null);
    setRailOpen(false);
    send(
      `Summarize my Granola meeting "${m.title}" on ${d.toLocaleString("en-IN")} IST` +
        `${m.granola_id ? ` (meeting id ${m.granola_id})` : ""} with ${c.name} (${statusWord(c)}). Give the ` +
        `attendees, a short summary, decisions, action items with owners, and follow-ups for the client. Use my ` +
        `stored meeting history (meeting_history) if it has this meeting, otherwise Granola.`,
      `Summarize "${m.title}" with ${c.name}.`,
    );
  }

  // ---------- turns ----------
  const handleTurn = (turn) => {
    if (turn.status === "needs_approval") push({ kind: "confirm", approvals: turn.approvals });
    else push({ kind: "reply", reply: turn.reply, todos: turn.todos || [], time: clockTime() });
  };

  async function run(call) {
    busyRef.current = true;
    setBusy(true);
    try {
      handleTurn(await call());
    } catch (e) {
      push({ kind: "error", message: e.message });
    } finally {
      busyRef.current = false;
      setBusy(false);
      inputRef.current?.focus();
    }
  }

  /** `display` is what appears in the chat; `message` is what the assistant receives (they differ for shortcuts). */
  function send(message, display = message) {
    const m = message.trim();
    if (!m || busyRef.current || !sessionId) return;
    push({ kind: "ask", text: display.trim() });
    run(async () => api.chat(await currentSession(), m));
  }

  function addMoreToDraft(points) {
    send(buildUpdateRequest(points), `Add to the email:\n${points.map((p) => `• ${p}`).join("\n")}`);
  }

  /** EOD for today (the EOD button) or for a day picked in the rail (iso = YYYY-MM-DD). */
  function writeEod(iso) {
    const today = todayIso();
    const day = iso && iso !== today ? iso : null;
    const d = day ? fromIso(day) : istWall();
    const long = formatDate(d, { day: "numeric", month: "long", year: "numeric" });
    setTopic({
      title: day ? `EOD · ${formatDate(d, { weekday: "short", day: "numeric", month: "short" })}` : "Today’s EOD",
      sub: long,
    });
    setActiveDay(day || today);
    setRailOpen(false);
    if (!day) {
      send(EOD_PROMPT, EOD_DISPLAY);
      return;
    }
    send(
      `Write an in-detail EOD report for ${long} from both the emails I received and the emails I sent on that day, ` +
        `and the meetings I attended that day (call read_day_emails for ${day}; it returns both). Read every thread ` +
        `in full, including every earlier message quoted or forwarded inside an email, and include every work ` +
        `meeting, so no important detail is left out. The report is for ${long}, not today: use ` +
        `that date in the subject and write the intro as "Please find below the detailed update on my work and ` +
        `progress for ${long}." Use my usual EOD format and send it to me for review with send_eod_report.`,
      `Write a detailed EOD report for ${long} from that day’s emails and meetings.`,
    );
  }

  /** Summary of the Granola meetings on one day (iso = YYYY-MM-DD), from the Meetings rail. */
  /** A day in the Meetings rail: that day's Granola meetings; click one for its notes. */
  function summarizeMeetings(iso) {
    const today = todayIso();
    const d = fromIso(iso);
    setTopic({
      title: iso === today ? "Today’s meetings" : `Meetings · ${formatDate(d, { weekday: "short", day: "numeric", month: "short" })}`,
      sub: formatDate(d, { day: "numeric", month: "long", year: "numeric" }),
    });
    setActiveDay(iso);
    setMeetingPane({ kind: "day", iso });
    setRailOpen(false);
  }

  /** One Granola meeting's notes (Summary, Action items, Transcript) in the main pane. */
  function openMeeting(m) {
    const d = istWall(m.start);
    setTopic({ title: m.title, sub: `${formatDate(d, { weekday: "short", day: "numeric", month: "short", year: "numeric" })} · ${clockTime(d)}` });
    setMeetingPane({ kind: "meeting", meeting: m });
    setLastMeeting(m);
    setRailOpen(false);
  }

  /** A Google Meet call opens like a Granola meeting: notes from its Meet transcript (ids "meet-<call id>"). */
  function openMeetCall(c) {
    openMeeting({ granola_id: `meet-${c.id}`, meet_id: c.id, title: c.title, start: c.start, end: c.end, people: c.people || [] });
  }

  /** "Ask about this meeting": the question goes to the assistant, with the meeting it is about. */
  function askAboutMeeting(m, question) {
    const d = istWall(m.start);
    setMeetingPane(null);
    setTopic({ title: `About · ${m.title}`, sub: formatDate(d, { day: "numeric", month: "long", year: "numeric" }) });
    send(
      m.meet_id
        ? `About my Google Meet call "${m.title}" on ${d.toLocaleString("en-IN")} IST (Google Meet call id ${m.meet_id}): ${question}\n\n` +
          `Use my stored meeting history (meeting_history) if it has this meeting, otherwise google_meet_transcript for this call.`
        : `About my meeting "${m.title}" on ${d.toLocaleString("en-IN")} IST (Granola meeting id ${m.granola_id}): ${question}\n\n` +
          `Use my stored meeting history (meeting_history) if it has this meeting, otherwise Granola's notes and transcript for it.`,
      question,
    );
  }

  async function saveManager(next) {
    const res = await api.setManager(next); // throws with a readable message
    setManager({ has_manager: res.has_manager, manager_email: res.manager_email || "" });
    toast(res.has_manager ? `${res.manager_email} will be in Cc on your EODs` : "No manager in Cc");
  }

  const sessionGetter = useRef(currentSession);
  sessionGetter.current = currentSession; // latest closure (userId), while `approve` itself stays stable
  const approve = useCallback((decisions) => {
    run(async () => api.approve(await sessionGetter.current(), decisions));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function copy(reply) {
    navigator.clipboard.writeText(reply).then(() => toast("Copied"), () => toast("Couldn't copy"));
  }

  // ---------- leave ----------
  // Load leave days around today once signed in (past 6 months, next 6 months).
  useEffect(() => {
    if (!sessionId) return;
    const now = istWall();
    const start = isoDate(new Date(now.getFullYear(), now.getMonth() - 6, 1));
    const end = isoDate(new Date(now.getFullYear(), now.getMonth() + 7, 0));
    api.leaveList(start, end).then((r) => setLeaveDays(new Set(r.leave))).catch(() => {});
    loadHolidays();
  }, [sessionId]);

  function loadHolidays() {
    const now = istWall();
    const start = isoDate(new Date(now.getFullYear() - 1, 0, 1));
    const end = isoDate(new Date(now.getFullYear() + 1, 11, 31));
    api.holidays(start, end)
      .then((r) => setHolidays(new Map(r.holidays.map((h) => [h.date, h.name]))))
      .catch(() => {});
  }

  async function uploadHolidays(file) {
    const res = await api.uploadHolidays(file); // throws with a readable message
    loadHolidays();
    toast(`Loaded ${res.count} holidays for ${res.years.join(", ")}`);
    return res;
  }


  // ---------- effects ----------
  useEffect(() => {
    document.body.classList.toggle("rail-open", railOpen);
  }, [railOpen]);

  useEffect(() => {
    const t = threadRef.current;
    if (t) t.scrollTo({ top: t.scrollHeight, behavior: "smooth" });
  }, [items, busy]);

  useEffect(() => autoGrow(inputRef.current), [text]);

  useEffect(() => {
    if (sessionId && mode) inputRef.current?.focus();
  }, [sessionId, mode]);

  // ---------- render ----------
  if (!sessionId) {
    return (
      <>
        <SignIn
          step={signinStep}
          email={userId}
          steps={steps}
          busy={signingIn}
          error={signinError}
          role={role}
          roles={roles}
          manager={manager}
          eod={eod}
          sharedLogins={sharedLogins}
          sharedPeople={sharedPeople}
          leaders={leaders}
          googleSignin={googleSignin}
          person={person}
          onEmail={(email, chosen, mgr, who) => {
            setRole(chosen);
            setManager(mgr);
            storage.set("role", chosen); // survives the trip to Google and back
            storage.set("manager", JSON.stringify(mgr));
            if (who) { setPerson(who); storage.set("person", who); } else { setPerson(""); storage.remove("person"); }
            signIn(email, { role: chosen, manager: mgr, person: who });
          }}
          onManager={(mgr) => {
            setManager(mgr);
            signIn(userId, { manager: mgr });
          }}
          onRole={(chosen) => {
            setRole(chosen);
            signIn(userId, { role: chosen });
          }}
          onConnect={connectApp}
          onBack={switchUser}
        />
        {toastMsg && <div className="toast" role="status">{toastMsg}</div>}
      </>
    );
  }

  const granola = apps.find((a) => a.slug.includes("granola"));
  const meetings = mode === "meetings";
  const tracker = mode === "tracker";
  const workbench = mode === "workbench";
  const crewMode = mode === "crew";

  const notices = sessionId && <CrewNotices userId={userId} onOpen={openCrew} />;

  if (role === CEO_ROLE) { // the CEO: their dashboard of the team's updates, and Crew (their reports' leave)
    return (
      <>
        {ceoCrew
          ? <main className="stage stage-crew is-standalone" aria-label="Crew">
              <Crew tab={crewTab} onTab={setCrewTab} standalone onBack={() => setCeoCrew(false)} onChanged={loadCrewInfo} toast={toast} />
            </main>
          : <Dashboard userId={userId} onSwitchUser={switchUser} onOpenCrew={() => openCrew("leave")} crewWaiting={crewInfo?.pending_for_me || 0} />}
        {notices}
        {toastMsg && <div className="toast" role="status">{toastMsg}</div>}
      </>
    );
  }

  if (previewing && dashPreview) { // the team checking the CEO's dashboard: same page, greeted as the CEO
    return (
      <>
        <Dashboard userId={leaders[0] || userId} preview onBack={() => setPreviewing(false)} />
        {toastMsg && <div className="toast" role="status">{toastMsg}</div>}
      </>
    );
  }

  if (!mode) {
    return (
      <>
        <Home userId={userId} granola={granola} showTracker={isRM} showWorkbench={isTech} onPick={openMode} onSwitchUser={switchUser}
          onPreviewDashboard={dashPreview ? () => setPreviewing(true) : null} crew={crewInfo} onOpenCrew={openCrew}
          role={role} onWriteEod={writeEodFromDashboard} />
        {notices}
        {toastMsg && <div className="toast" role="status">{toastMsg}</div>}
      </>
    );
  }

  // "More to say?" only on the latest reply, so the update always applies to the draft just written.
  const lastReplyId = [...items].reverse().find((it) => it.kind === "reply")?.id;

  return (
    <>
      <div className="shell">
        <Rail
          userId={userId}
          role={role}
          onTeam={isTech}
          activeDay={activeDay}
          leaveDays={leaveDays}
          holidays={holidays}
          manager={manager}
          eod={eod}
          onSetManager={saveManager}
          busy={busy}
          mode={mode}
          onMode={openMode}
          onMeetings={summarizeMeetings}
          upcomingMeetings={upcoming}
          onRefreshUpcoming={() => loadUpcoming(true)}
          onPrepMeeting={prepMeeting}
          clientFolders={isRM ? {
            ...clientData,
            onRefresh: () => loadClients(true),
            onClient: summarizeClient,
            onMeeting: openClientMeeting,
          } : null}
          onNewChat={newChat}
          onEod={writeEod}
          onSwitchUser={switchUser}
          apps={apps}
          onConnectApp={connectOptionalApp}
          crewTab={crewTab}
          crewInfo={crewInfo}
          onOpenCrew={openCrew}
          onDashboard={goDashboard}
        />
        <div className="scrim" onClick={() => setRailOpen(false)} />

        <main className="stage" hidden={tracker || workbench || crewMode}>
          <header className="stage-head">
            <button className="icon-btn only-narrow" type="button" aria-label="Open days" onClick={() => setRailOpen(true)}>
              <Icon name="menu" />
            </button>
            <div className="stage-title">
              <span id="stageTitle">{topic.title}</span>
              <span className="stage-sub">{topic.sub}</span>
            </div>
            {meetings && !meetingPane && lastMeeting && (
              <button className="btn btn-quiet btn-sm back-to-meeting" type="button" onClick={() => openMeeting(lastMeeting)}>
                <Icon name="back" />
                <span>Back to meeting</span>
              </button>
            )}
          </header>

          {meetings && meetingPane && (
            <div className="mtg-pane">
              <div className="mtg-pane-inner">
                {meetingPane.kind === "day"
                  ? <DayMeetings iso={meetingPane.iso} onOpen={openMeeting} onOpenMeet={openMeetCall} />
                  : <MeetingView key={meetingPane.meeting.granola_id} meeting={meetingPane.meeting} busy={busy} onAsk={askAboutMeeting} />}
              </div>
            </div>
          )}

          <div className="thread" ref={threadRef} hidden={Boolean(meetings && meetingPane)}>
            <div className="thread-inner">
              {items.length === 0 && (meetings ? (
                <MeetingsWelcome
                  busy={busy}
                  connected={Boolean(granola?.connected)}
                  connecting={connecting}
                  onPick={send}
                  onConnect={() => granola
                    ? connectOptionalApp(granola.slug)
                    : toast("Granola isn’t set up on the server: add granola_mcp to COMPOSIO_OPTIONAL_TOOLKITS.")}
                />
              ) : (
                <Welcome busy={busy} onPick={send} onEod={() => writeEod()} />
              ))}
              {items.map((it) => {
                if (it.kind === "ask") return <Ask key={it.id} text={it.text} />;
                if (it.kind === "error") return <Notice key={it.id} message={it.message} />;
                if (it.kind === "confirm") return <Confirm key={it.id} approvals={it.approvals} onSubmit={approve} getSession={() => sessionGetter.current()} />;
                return (
                  <Reply
                    key={it.id}
                    reply={it.reply}
                    todos={it.todos}
                    time={it.time}
                    busy={busy}
                    onCopy={() => copy(it.reply)}
                    onAddMore={it.id === lastReplyId ? addMoreToDraft : undefined}
                  />
                );
              })}
              {busy && <Working />}
            </div>
          </div>

          <form
            className="composer"
            hidden={Boolean(meetings && meetingPane)}
            onSubmit={(e) => {
              e.preventDefault();
              send(text);
              setText("");
            }}
          >
            {!meetings && items.length > 0 && ( // the welcome screen already has the big "Write today's EOD" card
              <div className="composer-actions">
                <button className="eod-btn" type="button" disabled={busy} onClick={() => writeEod()}>
                  <Icon name="mail" />
                  <span>Write today’s EOD</span>
                </button>
              </div>
            )}
            <div className="composer-box">
              <textarea
                ref={inputRef}
                rows={1}
                placeholder={meetings ? "Ask about your meetings…" : "Ask about your email…"}
                aria-label="Message"
                value={text}
                disabled={busy}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    e.currentTarget.form.requestSubmit();
                  }
                }}
              />
              <button className="send" type="submit" aria-label="Send" disabled={busy}>
                <Icon name="send" />
              </button>
            </div>
            <p className="composer-hint">
              <kbd>Enter</kbd> to send · <kbd>Shift</kbd>+<kbd>Enter</kbd> for a new line
            </p>
          </form>
        </main>

        {crewMode && (
          <main className="stage stage-crew" aria-label="Crew">
            <Crew tab={crewTab} onTab={setCrewTab} onMenu={() => setRailOpen(true)} onChanged={loadCrewInfo}
              onUploadHolidays={role === "Human Resources" ? uploadHolidays : null} toast={toast} />
          </main>
        )}

        {workbench && (
          <main className="stage stage-workbench" aria-label="Workbench">
            <Workbench onMenu={() => setRailOpen(true)} />
          </main>
        )}

        {trackerOpened && (
          <main className="stage stage-tracker" hidden={!tracker} aria-label="Client Tracker">
            {/* the tracker page has its own title bar; this strip only appears on narrow screens, for the menu */}
            <header className="stage-head tracker-head">
              <button className="icon-btn only-narrow" type="button" aria-label="Open menu" onClick={() => setRailOpen(true)}>
                <Icon name="menu" />
              </button>
            </header>
            {/* same origin: the page reads and saves /api/tracker with the sign-in cookie (only this user's data) */}
            <iframe className="tracker-frame" src="/tracker/index.html" title="Client Tracker" />
          </main>
        )}

      </div>
      {notices}
      {toastMsg && <div className="toast" role="status">{toastMsg}</div>}
    </>
  );
}
