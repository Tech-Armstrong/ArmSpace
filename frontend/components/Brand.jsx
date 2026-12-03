"use client";
import { useEffect, useState } from "react";

import Icon from "./Icon";

/** ArmSpace logo + name. `size`: "lg" (sign-in, home) or "sm" (left rail). */
export function Brand({ size = "lg" }) {
  return (
    <div className={`brand brand-${size}`}>
      <img className="brand-logo" src="/armspace-logo.svg" alt="" aria-hidden="true" />
      <span className="brand-name">Arm<em>Space</em></span>
    </div>
  );
}

const THEME_KEY = "theme"; // "light" | "dark"; nothing stored = follow the system

function currentTheme() {
  const set = document.documentElement.dataset.theme;
  if (set === "light" || set === "dark") return set;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

/** Light / dark switch. Follows the system until the user picks; the pick is remembered on this device. */
export function ThemeToggle({ className = "" }) {
  const [theme, setTheme] = useState(null); // null until mounted (the server doesn't know the theme)

  useEffect(() => {
    setTheme(currentTheme());
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => { if (!localStorage.getItem(THEME_KEY)) setTheme(currentTheme()); };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  function toggle() {
    const next = currentTheme() === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem(THEME_KEY, next); } catch { /* private mode: still switches for this visit */ }
    setTheme(next);
  }

  const dark = theme === "dark";
  return (
    <button
      type="button"
      className={`theme-toggle ${className}`}
      onClick={toggle}
      aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
      title={dark ? "Light mode" : "Dark mode"}
      aria-pressed={dark}
    >
      <span className="theme-track" aria-hidden="true">
        <span className="theme-thumb"><Icon name={dark ? "moon" : "sun"} /></span>
      </span>
    </button>
  );
}
