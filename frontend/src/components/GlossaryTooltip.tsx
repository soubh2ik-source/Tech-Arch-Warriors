"use client";

import React, { useId, useState, useRef, useEffect } from "react";
import { GLOSSARY } from "@/content/glossary";

export interface GlossaryTooltipProps {
  /** Key in GLOSSARY (frontend/src/content/glossary.ts) */
  termKey: keyof typeof GLOSSARY | string;
  /** Visible inline text; defaults to the glossary entry's term */
  children?: React.ReactNode;
  className?: string;
}

/**
 * Accessible inline glossary tooltip supporting hover, keyboard focus,
 * tap/click toggle, and Escape to dismiss.
 */
export const GlossaryTooltip: React.FC<GlossaryTooltipProps> = ({
  termKey,
  children,
  className = "",
}) => {
  const entry = GLOSSARY[termKey];
  const [open, setOpen] = useState(false);
  const tipId = useId();
  const wrapRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    const onPointerDown = (e: PointerEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [open]);

  if (!entry) {
    return <>{children}</>;
  }

  return (
    <span
      ref={wrapRef}
      className={`glossary-term-wrap ${className}`.trim()}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        type="button"
        className="glossary-term-btn"
        aria-describedby={open ? tipId : undefined}
        aria-expanded={open}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((prev) => !prev);
        }}
      >
        {children ?? entry.term}
      </button>
      {open && (
        <span id={tipId} role="tooltip" className="glossary-tooltip-box">
          <strong className="glossary-tooltip-title">{entry.term}</strong>
          <span className="glossary-tooltip-text">{entry.plain}</span>
        </span>
      )}
    </span>
  );
};

export default GlossaryTooltip;
