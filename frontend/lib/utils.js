// Small helpers: sanitized markdown/HTML, storage, dates, text.
import DOMPurify from "dompurify";
import { marked } from "marked";

function openLinksInNewTab(html) {
  const tpl = document.createElement("template");
  tpl.innerHTML = html;
  tpl.content.querySelectorAll("a").forEach((a) => {
    a.target = "_blank";
    a.rel = "noopener noreferrer";
  });
  return tpl.innerHTML;
}

// Strikethrough only for ~~double~~ tildes. marked also strikes text between single tildes, so a summary that says
// "~₹5 lakh ... ~₹1 lakh" (meaning "about") came out crossed out. A single ~ stays a plain character.
marked.use({
  tokenizer: {
    del(src) {
      const m = /^~~(?=[^\s~])([\s\S]*?[^\s~])~~(?=[^~]|$)/.exec(src);
      if (m) return { type: "del", raw: m[0], text: m[1], tokens: this.lexer.inlineTokens(m[1]) };
      return undefined; // not false: false would fall back to marked's own rule, which takes single tildes
    },
  },
});

/** Markdown from the assistant -> safe HTML. Email content is untrusted, so always sanitize. */
export function markdownToHtml(md) {
  // breaks: keep single line breaks (e.g. "Thanks,\nAishwarya" in a draft) instead of joining the lines.
  return openLinksInNewTab(DOMPurify.sanitize(marked.parse(md || "", { async: false, breaks: true })));
}

/** An HTML email body -> safe HTML for the preview. */
export function sanitizeEmailHtml(html) {
  return openLinksInNewTab(DOMPurify.sanitize(html, { FORBID_TAGS: ["style", "img"], FORBID_ATTR: ["style"] }));
}

export const LOOKS_LIKE_HTML = /<\/?(p|br|div|ul|ol|li|strong|b|em|i|h[1-6]|table|span|a)\b[^>]*>/i;

/** Markdown -> readable plain text for the editable notes summary (keeps list numbers and bullets). */
export function toPlain(md) {
  return md
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, "$1 ($2)")
    .replace(/(\*\*|__)(.+?)\1/g, "$2")
    .replace(/(^|[^*\w])[*_]([^*_\n]+)[*_](?=[^*\w]|$)/g, "$1$2")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/^\s*[-*]\s+/gm, "• ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

export const storage = {
  get(k) {
    try { return localStorage.getItem(k); } catch { return null; }
  },
  set(k, v) {
    try { localStorage.setItem(k, v); } catch { /* private mode */ }
  },
  remove(k) {
    try { localStorage.removeItem(k); } catch { /* private mode */ }
  },
};

// ---------- dates and times: always India time (IST), whatever time zone the device is set to ----------
// Every date the app shows is an "IST wall-clock" Date: its local fields (getHours, getDate, ...) are the time in
// India. istWall() is now; istWall(serverTimestamp) is that moment in India. Build them only with istWall (never
// pass one through istWall twice), and format them with formatDate / clockTime / isoDate as before.
export const IST = "Asia/Kolkata";
const IST_PARTS = new Intl.DateTimeFormat("en-GB", {
  timeZone: IST, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  second: "2-digit", hourCycle: "h23",
});
export function istWall(value = Date.now()) {
  const t = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(t.getTime())) return t;
  const p = Object.fromEntries(IST_PARTS.formatToParts(t).map((x) => [x.type, x.value]));
  return new Date(Number(p.year), Number(p.month) - 1, Number(p.day), Number(p.hour) % 24, Number(p.minute), Number(p.second));
}

/** Today's date in India, YYYY-MM-DD. */
export const todayIso = () => isoDate(istWall());

export function isoDate(d) {
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

export function fromIso(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}

export function formatDate(d, opts) {
  return d.toLocaleDateString("en-GB", opts);
}

export function clockTime(d = istWall()) {
  return d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
}

export function autoGrow(t, max = 200) {
  if (!t) return;
  t.style.height = "auto";
  t.style.height = `${Math.min(t.scrollHeight, max)}px`;
}

let nextId = 0;
export const uid = () => `m${++nextId}`;

// "Remember me" on the sign-in page: ticked unless this device was told otherwise
const REMEMBER_KEY = "remember-me";
export function rememberMe() {
  try { return localStorage.getItem(REMEMBER_KEY) !== "0"; } catch { return true; }
}
export function setRememberMe(on) {
  try { localStorage.setItem(REMEMBER_KEY, on ? "1" : "0"); } catch { /* private mode: the default is used */ }
}
