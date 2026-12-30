"use client";
import { useCallback, useEffect, useRef, useState } from "react";

// What each page last loaded, kept while the app is open: going back to a page shows it at once and refreshes it
// quietly in the background, instead of a loader every time. Cleared when someone else signs in (clearLive).
const store = new Map();

export function clearLive() {
  store.clear();
}

/** [data, error, reload, setData] for `key`, loaded with `fetcher`. Shows the last copy straight away, then the
 * fresh one. A failed refresh keeps the copy on screen (the error shows only when there is nothing to show).
 * `rev` reloads it when it changes (the live check saw something new). */
export function useLive(key, fetcher, rev = 0) {
  const [data, setData] = useState(() => store.get(key) ?? null);
  const [error, setError] = useState("");
  const [shownKey, setShownKey] = useState(key);
  const fetchRef = useRef(fetcher);
  fetchRef.current = fetcher;
  const keyRef = useRef(key);
  keyRef.current = key;
  if (shownKey !== key) { // another key (the next month...): its last copy, or nothing yet
    setShownKey(key);
    setData(store.get(key) ?? null);
    setError("");
  }

  const reload = useCallback(async () => {
    try {
      const d = await fetchRef.current();
      store.set(key, d);
      setData((old) => (keyRef.current === key ? d : old)); // a slow answer for a key we've left is dropped
      setError("");
      return d;
    } catch (e) {
      if (!store.has(key)) setError(e.message || "Something went wrong.");
      return null;
    }
  }, [key]);

  useEffect(() => { reload(); }, [reload, rev]);

  const set = useCallback((d) => {
    setData((old) => {
      const next = typeof d === "function" ? d(old) : d;
      store.set(key, next);
      return next;
    });
  }, [key]);

  return [data, error, reload, set];
}
