import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

/** @type {import('next').NextConfig} */
const isDev = process.env.NODE_ENV !== "production";
const here = path.dirname(fileURLToPath(import.meta.url));
// Where the Python API (server.py) runs. `npm run dev` starts it for you if it isn't running yet.
const API_URL = (process.env.API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

// PUBLIC_URL lives in backend/.env, which Next.js doesn't read by itself.
function projectEnv(name) {
  if (process.env[name]) return process.env[name];
  try {
    const line = readFileSync(path.join(here, "..", "backend", ".env"), "utf8").split(/\r?\n/).find((l) => l.startsWith(`${name}=`));
    return line ? line.slice(name.length + 1).trim().replace(/^["']|["']$/g, "") : "";
  } catch {
    return "";
  }
}

function hostOf(url) {
  try {
    return url ? [new URL(url).hostname] : [];
  } catch {
    return [];
  }
}

const nextConfig = {
  // This folder is the app root (there is another package.json one level up; ignore it).
  turbopack: { root: here },
  outputFileTracingRoot: here,
  agentRules: false, // don't write an AGENTS.md into this folder on `next dev`
  // `next dev` blocks its scripts for unknown hosts. Allow the usual tunnel domains (Cloudflare Tunnel, ngrok,
  // VS Code port forwarding, localtunnel) and the host in PUBLIC_URL, plus any in DEV_ORIGINS (comma separated).
  allowedDevOrigins: [
    "*.trycloudflare.com",
    "*.ngrok-free.app",
    "*.ngrok.app",
    "*.ngrok.io",
    "*.devtunnels.ms",
    "*.loca.lt",
    ...hostOf(projectEnv("PUBLIC_URL")),
    ...(process.env.DEV_ORIGINS || "").split(",").map((s) => s.trim()).filter(Boolean),
  ],
  // `npm run build` writes a static site to ./out, which server.py serves at http://127.0.0.1:8000.
  output: isDev ? undefined : "export",
  // `npm run dev` (http://localhost:3000): forward API calls to server.py.
  ...(isDev && {
    async rewrites() {
      return [{ source: "/api/:path*", destination: `${API_URL}/api/:path*` }];
    },
  }),
};

export default nextConfig;
