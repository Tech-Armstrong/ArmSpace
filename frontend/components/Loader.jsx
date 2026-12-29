"use client";

/**
 * ArmSpace's loader: two arcs turning opposite ways (brand blue outside, brand green inside) round a pulsing dot.
 *   <Loader label="Loading Crew…" />          a centred block, for a page or a section
 *   <Loader label="Reading Granola…" inline /> a small ring beside the text, for a line in a list
 */
export default function Loader({ label = "Loading…", inline = false, className = "" }) {
  if (inline) {
    return (
      <span className={`loader is-inline ${className}`} role="status" aria-live="polite">
        <span className="loader-ring" aria-hidden="true" />
        <span className="loader-label">{label}</span>
      </span>
    );
  }
  return (
    <div className={`loader ${className}`} role="status" aria-live="polite">
      <span className="loader-mark" aria-hidden="true">
        <span className="loader-arc is-outer" />
        <span className="loader-arc is-inner" />
        <span className="loader-dot" />
      </span>
      <span className="loader-label">{label}</span>
    </div>
  );
}
