"use client";
import dynamic from "next/dynamic";

import { Brand } from "@/components/Brand";

const RETRY_KEY = "appLoadRetried";

function Loading() {
  return (
    <div className="signin">
      <div className="signin-inner">
        <Brand />
        <p className="signin-lede signin-wait">Loading…</p>
      </div>
    </div>
  );
}

/** Load the app; if its code fails to load (e.g. `next dev` was still compiling it), reload the page once. */
function loadApp() {
  return import("@/components/App")
    .then((mod) => {
      try { sessionStorage.removeItem(RETRY_KEY); } catch { /* private mode */ }
      return mod;
    })
    .catch((err) => {
      let retried = true;
      try {
        retried = sessionStorage.getItem(RETRY_KEY) === "1";
        if (!retried) sessionStorage.setItem(RETRY_KEY, "1");
      } catch { /* private mode: don't loop */ }
      if (!retried) {
        window.location.reload();
        return { default: Loading }; // keep showing "Loading…" until the reload happens
      }
      throw err;
    });
}

// The app only runs in the browser (it reads localStorage and talks to server.py), so skip server rendering.
// `loading` shows while the code downloads (or compiles, on the first visit with `npm run dev`) instead of a blank page.
const App = dynamic(loadApp, { ssr: false, loading: Loading });

export default function Page() {
  return <App />;
}
