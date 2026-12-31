import type { PDFFont } from "pdf-lib";

/**
 * Character map turning common Unicode punctuation/symbols into WinAnsi-safe
 * equivalents so standard Helvetica fonts never throw on unsupported glyphs.
 */
const CHAR_REPLACEMENTS: Record<string, string> = {
  "\u2018": "'",
  "\u2019": "'",
  "\u201A": "'",
  "\u201B": "'",
  "\u201C": '"',
  "\u201D": '"',
  "\u201E": '"',
  "\u2013": "-",
  "\u2014": "-",
  "\u2015": "-",
  "\u2212": "-",
  "\u2026": "...",
  "\u2022": "-",
  "\u00B7": "-",
  "\u00A0": " ",
  "\u202F": " ",
  "\u2009": " ",
  "\u200B": "",
  "\u200C": "",
  "\u200D": "",
  "\uFEFF": "",
  "\u00D7": "x",
  "\u2264": "<=",
  "\u2265": ">=",
  "\u2192": "->",
  "\u2190": "<-",
  "\u2194": "<->",
  "\u2032": "'",
  "\u2033": '"',
};

/**
 * Sanitizes any text string for pdf-lib StandardFonts (WinAnsi / Latin-1 range).
 * Drops control characters and emojis/glyphs outside printable WinAnsi.
 */
export function sanitizePdfText(input: string | null | undefined): string {
  if (!input) return "";
  let normalized = String(input);

  for (const [src, dst] of Object.entries(CHAR_REPLACEMENTS)) {
    if (normalized.includes(src)) {
      normalized = normalized.split(src).join(dst);
    }
  }

  const out: string[] = [];
  for (const ch of normalized) {
    const cp = ch.codePointAt(0);
    if (cp === undefined) continue;
    if (cp === 0x09 || cp === 0x0a || cp === 0x0d) {
      out.push(" ");
      continue;
    }
    if (cp >= 0x20 && cp <= 0x7e) {
      out.push(ch);
      continue;
    }
    if (cp >= 0xc0 && cp <= 0xff && cp !== 0xd7 && cp !== 0xf7) {
      out.push(ch);
      continue;
    }
    if (cp === 0xb0 || cp === 0xb1 || cp === 0x25) {
      out.push(ch);
      continue;
    }
    const folded = ch.normalize("NFKD").replace(/[\u0300-\u036f]/g, "");
    for (const fch of folded) {
      const fcp = fch.codePointAt(0);
      if (fcp !== undefined && fcp >= 0x20 && fcp <= 0x7e) {
        out.push(fch);
      }
    }
  }

  return out.join("").replace(/[ ]{2,}/g, " ").trim();
}

export const MAX_CASE_LABEL_LENGTH = 40;

/**
 * Strips control characters, collapses whitespace, and enforces a 40-char cap
 * on the optional user-entered Case label.
 */
export function sanitizeCaseLabel(raw: string | null | undefined): string {
  if (!raw) return "";
  const noControls = String(raw).replace(/[\u0000-\u001F\u007F-\u009F]/g, " ");
  return noControls.replace(/\s+/g, " ").trim().slice(0, MAX_CASE_LABEL_LENGTH);
}

/**
 * Creates a formal random report number in the format:
 * PA-YYYYMMDD-XXXX (random uppercase hex, NOT derived from the image).
 */
export function createShortReportId(date: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  const dayStamp = `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}`;
  const bytes = new Uint8Array(2);
  if (typeof globalThis.crypto !== "undefined" && globalThis.crypto.getRandomValues) {
    globalThis.crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  const suffix = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("").toUpperCase();
  return `PA-${dayStamp}-${suffix}`;
}

/**
 * Formats a Date in local time with an unambiguous UTC offset, e.g.:
 * "2026-12-31 14:25 (UTC+05:30)"
 */
export function formatReportTimestamp(date: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  const year = date.getFullYear();
  const month = pad(date.getMonth() + 1);
  const day = pad(date.getDate());
  const hour = pad(date.getHours());
  const minute = pad(date.getMinutes());

  const offsetMin = -date.getTimezoneOffset();
  const sign = offsetMin >= 0 ? "+" : "-";
  const absMin = Math.abs(offsetMin);
  const offH = pad(Math.floor(absMin / 60));
  const offM = pad(absMin % 60);

  return `${year}-${month}-${day} ${hour}:${minute} (UTC${sign}${offH}:${offM})`;
}

/**
 * Builds the privacy-minimal PDF download filename:
 * PulmoAI_Report_YYYYMMDD-HHmm_<shortID>.pdf
 */
export function buildReportFilename(reportId: string, date: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  const stamp = `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}-${pad(date.getHours())}${pad(date.getMinutes())}`;
  const cleaned = sanitizePdfText(reportId).replace(/[^A-Za-z0-9]/g, "");
  const shortSuffix = cleaned.slice(-6) || "REPORT";
  return `PulmoAI_Report_${stamp}_${shortSuffix}.pdf`;
}

/**
 * Word-wraps text cleanly to fit maxWidth using actual font metrics.
 * Also hard-splits single tokens longer than maxWidth.
 */
export function wrapTextToWidth(
  text: string,
  font: PDFFont,
  fontSize: number,
  maxWidth: number
): string[] {
  const clean = sanitizePdfText(text);
  if (!clean) return [];

  const words = clean.split(" ");
  const lines: string[] = [];
  let current = "";

  const pushHardSplit = (token: string) => {
    let chunk = "";
    for (const ch of token) {
      const candidate = chunk + ch;
      if (chunk && font.widthOfTextAtSize(candidate, fontSize) > maxWidth) {
        lines.push(chunk);
        chunk = ch;
      } else {
        chunk = candidate;
      }
    }
    if (chunk) current = chunk;
  };

  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word;
    if (font.widthOfTextAtSize(candidate, fontSize) <= maxWidth) {
      current = candidate;
      continue;
    }

    if (current) {
      lines.push(current);
      current = "";
    }

    if (font.widthOfTextAtSize(word, fontSize) <= maxWidth) {
      current = word;
    } else {
      pushHardSplit(word);
    }
  }

  if (current) {
    lines.push(current);
  }

  return lines;
}
