// `npm run dev`: the web app on http://localhost:3000 with live reload, plus the Python API it talks to.
// - If the API (server.py) is already running on API_URL (default http://127.0.0.1:8000), it is reused.
// - Otherwise backend/server.py is started with the venv's Python, and stopped again with Ctrl+C.
// `npm run dev:web` starts only the web app.
// `npm run tunnel`: the same, plus a Cloudflare quick tunnel so other devices can open it; the API is started with
//   PUBLIC_URL set to the tunnel's (new, random) address, so Google sign-in comes back to it.
import { spawn } from "node:child_process";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const project = path.resolve(frontend, "..");
const backend = path.join(project, "backend"); // server.py, .env
const API_URL = (process.env.API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const win = process.platform === "win32";

/** A value from backend/.env. */
function readEnvValue(name) {
  try {
    const line = readFileSync(path.join(backend, ".env"), "utf8").split(/\r?\n/).find((l) => l.startsWith(`${name}=`));
    return line ? line.slice(name.length + 1).trim().replace(/^["']|["']$/g, "") : "";
  } catch {
    return "";
  }
}

function findPython() {
  const candidates = win
    ? ["venv/Scripts/python.exe", ".venv/Scripts/python.exe"]
    : ["venv/bin/python", ".venv/bin/python"];
  // venv next to backend/ and frontend/, or inside backend/
  const found = candidates.flatMap((c) => [path.join(project, c), path.join(backend, c)]).find((p) => existsSync(p));
  return found || (win ? "python" : "python3");
}

/** A backend started separately keeps running old code until it is restarted: say so when that's the case. */
async function warnIfStale() {
  try {
    const me = await (await fetch(`${API_URL}/api/me`, { signal: AbortSignal.timeout(3000) })).json();
    const newest = Math.max(...readdirSync(backend).filter((f) => f.endsWith(".py"))
      .map((f) => statSync(path.join(backend, f)).mtimeMs));
    if (!me.started_at || me.started_at * 1000 < newest - 1000) {
      console.log("\n[dev] WARNING: the backend on port 8000 started before the latest changes to backend/*.py,\n"
        + "      so it is running old code (new features will show 404 errors).\n"
        + "      Restart it: Ctrl+C in its window, then `python server.py --reload` (or close it and run npm run dev"
        + " again,\n      which starts an auto-reloading one).\n");
    }
  } catch { /* can't tell: say nothing */ }
}

async function apiUp() {
  try {
    const res = await fetch(`${API_URL}/api/me`, { signal: AbortSignal.timeout(1500) });
    return res.ok;
  } catch {
    return false;
  }
}

async function waitForApi(seconds) {
  for (let i = 0; i < seconds; i++) {
    if (await apiUp()) return true;
    await new Promise((r) => setTimeout(r, 1000));
  }
  return false;
}

const children = [];
function run(cmd, args, opts, label) {
  const child = spawn(cmd, args, { stdio: "inherit", ...opts });
  child.on("exit", (code) => {
    if (!stopping) {
      console.log(`\n[dev] ${label} stopped (exit ${code}). Stopping everything.`);
      stop(code ?? 1);
    }
  });
  children.push(child);
  return child;
}

let stopping = false;
function stop(code = 0) {
  stopping = true;
  for (const c of children) {
    if (c.exitCode === null) {
      if (win) spawn("taskkill", ["/pid", String(c.pid), "/T", "/F"], { stdio: "ignore" });
      else c.kill("SIGINT");
    }
  }
  setTimeout(() => process.exit(code), 500);
}
process.on("SIGINT", () => stop(0));
process.on("SIGTERM", () => stop(0));

// ---------- optional public tunnel (`npm run tunnel`) ----------
const TUNNEL = process.argv.includes("--tunnel");

function findCloudflared() {
  const known = win
    ? ["C:\\Program Files (x86)\\cloudflared\\cloudflared.exe", "C:\\Program Files\\cloudflared\\cloudflared.exe"]
    : ["/usr/local/bin/cloudflared", "/opt/homebrew/bin/cloudflared", "/usr/bin/cloudflared"];
  return known.find((p) => existsSync(p)) || "cloudflared"; // else hope it's on PATH
}

/** Start a Cloudflare quick tunnel to the web app and return its https address (new on every start). */
function startTunnel() {
  const bin = findCloudflared();
  console.log("[dev] Starting a Cloudflare tunnel to http://localhost:3000 ...");
  return new Promise((resolve, reject) => {
    const child = spawn(bin, ["tunnel", "--no-autoupdate", "--url", "http://localhost:3000"],
      { stdio: ["ignore", "pipe", "pipe"] });
    children.push(child);
    let found = null;
    const timer = setTimeout(() => reject(new Error("cloudflared didn't report an address within 60 seconds")), 60000);
    const onData = (buf) => {
      const text = buf.toString();
      const m = !found && text.match(/https:\/\/[a-z0-9-]+\.trycloudflare\.com/);
      if (m) {
        found = m[0];
        clearTimeout(timer);
        resolve(found);
      }
      for (const line of text.split(/\r?\n/)) {  // keep cloudflared's chatter out; show only its real errors
        if (/\sERR\s/.test(line) && !/Cannot determine default (configuration|origin certificate)/.test(line)) {
          process.stderr.write(`[tunnel] ${line}\n`);
        }
      }
    };
    child.stdout.on("data", onData);
    child.stderr.on("data", onData);
    child.on("error", () => {
      clearTimeout(timer);
      reject(new Error("cloudflared isn't installed. Install it: winget install --id Cloudflare.cloudflared"));
    });
    child.on("exit", (code) => {
      if (!found) { clearTimeout(timer); reject(new Error(`cloudflared stopped (exit ${code})`)); }
      else if (!stopping) { console.log("\n[dev] The tunnel stopped. Stopping everything."); stop(1); }
    });
  });
}

let publicUrl = "";
if (TUNNEL) {
  if (await apiUp()) {
    console.log(`[dev] Another API is already running at ${API_URL}. Stop it first (Ctrl+C in its window), so this one`
      + " can start with the tunnel's address for Google sign-in.");
    process.exit(1);
  }
  try {
    publicUrl = await startTunnel();
  } catch (e) {
    console.log(`[dev] ${e.message}`);
    stop(1);
    await new Promise(() => {}); // wait for stop() to exit
  }
}

if (await apiUp()) {
  console.log(`[dev] Using the API that is already running at ${API_URL}`);
  await warnIfStale();
} else {
  const python = findPython();
  console.log(`[dev] Starting the API: ${python} server.py  (in ${backend})`);
  const url = new URL(API_URL);
  const env = {
    ...process.env, PORT: url.port || "8000", PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8",
    RELOAD: process.env.RELOAD ?? "1", // restart the backend by itself when its code changes
  };
  if (publicUrl) env.PUBLIC_URL = publicUrl; // Google sign-in returns to the tunnel (overrides .env)
  else if (/trycloudflare\.com/.test(process.env.PUBLIC_URL || readEnvValue("PUBLIC_URL"))) {
    env.PUBLIC_URL = ""; // an old quick-tunnel address in .env would break sign-in on localhost
  }
  run(python, ["server.py"], { cwd: backend, env }, "API (server.py)");
  if (!(await waitForApi(90))) {
    console.log("[dev] The API didn't come up within 90 seconds; the page will show errors until it does.");
  }
}

console.log("[dev] Starting the web app on http://localhost:3000");
const nextBin = path.join(frontend, "node_modules", "next", "dist", "bin", "next");
run(process.execPath, [nextBin, "dev", "-p", "3000"], { cwd: frontend }, "Web app (next dev)");

/** `next dev` compiles a page on its first visit; do that now, so the first browser visit isn't a blank wait. */
async function warmUp() {
  for (let i = 0; i < 120; i++) {
    try {
      const res = await fetch("http://localhost:3000/", { signal: AbortSignal.timeout(60000) });
      if (res.ok) {
        const html = await res.text();
        const scripts = [...html.matchAll(/<script[^>]+src="([^"]+)"/g)].map((m) => m[1]);
        await Promise.all(scripts.map((src) =>
          fetch(new URL(src, "http://localhost:3000/"), { signal: AbortSignal.timeout(60000) }).then((r) => r.arrayBuffer())
            .catch(() => {})));
        console.log("\n[dev] Ready: open http://localhost:3000\n");
        return;
      }
    } catch { /* not listening yet */ }
    await new Promise((r) => setTimeout(r, 1000));
  }
}
warmUp();

if (publicUrl) {
  setTimeout(() => {
    const line = "=".repeat(Math.max(40, publicUrl.length + 10));
    console.log(`\n${line}\n  Public address (share this):  ${publicUrl}\n  Google sign-in returns here automatically.`
      + `\n  It changes every time you start \`npm run tunnel\`.\n${line}\n`);
  }, 3000);
}
