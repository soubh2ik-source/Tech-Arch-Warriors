import { PDFDocument, StandardFonts, type PDFImage } from "pdf-lib";
import { REPORT_COPY } from "../../content/reportCopy";
import { getReportDisplayModel } from "./displayModel";
import { sanitizeCaseLabel, sanitizePdfText } from "./sanitize";
import {
  REPORT_SECTIONS,
  createReportPalette,
  drawPageFooter,
  drawPageLetterhead,
  drawTitleBlock,
  drawTopAlertBannerIfNeeded,
} from "./sections";
import type {
  EmbeddedImageAsset,
  PdfDrawContext,
  ReportAssets,
  ReportData,
  TrimLevel,
} from "./types";

/** A4 Portrait with exact 20 mm margins (20 * 72 / 25.4 = 56.69 pt). */
const A4_WIDTH = 595.28;
const A4_HEIGHT = 841.89;
const MARGIN_X = 56.69;
const TOP_Y = A4_HEIGHT - 56.69 - 74; // below letterhead + navy rule
const BOTTOM_Y = 92; // above footer navy rule + 20 mm bottom margin
const MAX_PAGES = 2;

async function embedAsset(
  doc: PDFDocument,
  asset?: EmbeddedImageAsset | null
): Promise<PDFImage | null> {
  if (!asset || !asset.bytes || asset.bytes.byteLength === 0) return null;
  try {
    return asset.format === "png"
      ? await doc.embedPng(asset.bytes)
      : await doc.embedJpg(asset.bytes);
  } catch {
    return null;
  }
}

function paintWhitePageBackground(page: ReturnType<PDFDocument["addPage"]>, palette: ReturnType<typeof createReportPalette>): void {
  page.drawRectangle({
    x: 0,
    y: 0,
    width: A4_WIDTH,
    height: A4_HEIGHT,
    color: palette.white,
  });
}

async function renderAttempt(
  data: ReportData,
  assets: ReportAssets,
  trimLevel: TrimLevel
): Promise<{ bytes: Uint8Array; pageCount: number; overflowed: boolean }> {
  const doc = await PDFDocument.create();
  const palette = createReportPalette();

  // Privacy-clean PDF metadata: no usernames, file paths, filenames, or case labels.
  doc.setTitle(sanitizePdfText("Automated Lung CT Analysis Report"));
  doc.setLanguage("en");
  doc.setProducer("PulmoAI");
  doc.setCreator("");
  doc.setAuthor("");
  doc.setSubject("");
  doc.setKeywords([]);

  const fontRegular = await doc.embedFont(StandardFonts.Helvetica);
  const fontBold = await doc.embedFont(StandardFonts.HelveticaBold);

  const [embeddedScan, embeddedHeatmap, embeddedLogo] = await Promise.all([
    embedAsset(doc, assets.scanImage),
    embedAsset(doc, assets.heatmapImage),
    embedAsset(doc, assets.logoImage),
  ]);

  const sanitizedData: ReportData = {
    ...data,
    caseLabel: sanitizeCaseLabel(data.caseLabel) || null,
    includeReviewerNotes: data.includeReviewerNotes ?? true,
  };

  const display = getReportDisplayModel({
    result: sanitizedData.result,
    explainResult: sanitizedData.explainResult,
    benignCheckOverride: sanitizedData.benignCheckOverride,
    includeHeatmap: sanitizedData.includeHeatmap,
    scanCheckPassed: sanitizedData.scanCheckPassed,
    customCutoff: sanitizedData.customCutoff ?? null,
    cutoffRatesLine: sanitizedData.cutoffRatesLine ?? null,
  });

  const firstPage = doc.addPage([A4_WIDTH, A4_HEIGHT]);
  paintWhitePageBackground(firstPage, palette);

  const ctx: PdfDrawContext = {
    doc,
    pages: [firstPage],
    pageIndex: 0,
    y: TOP_Y,
    pageWidth: A4_WIDTH,
    pageHeight: A4_HEIGHT,
    marginX: MARGIN_X,
    contentWidth: A4_WIDTH - MARGIN_X * 2,
    topY: TOP_Y,
    bottomY: BOTTOM_Y,
    fontRegular,
    fontBold,
    palette,
    trimLevel,
    data: sanitizedData,
    display,
    assets,
    embeddedScan,
    embeddedHeatmap,
    embeddedLogo,
    hasHeatmapSection: Boolean(display.heatmap && embeddedHeatmap),
    overflowed: false,
    startNewPage: () => {
      if (ctx.pages.length >= MAX_PAGES) {
        ctx.overflowed = true;
        return;
      }
      const nextPage = doc.addPage([A4_WIDTH, A4_HEIGHT]);
      paintWhitePageBackground(nextPage, palette);
      ctx.pages.push(nextPage);
      ctx.pageIndex = ctx.pages.length - 1;
      ctx.y = TOP_Y;
    },
    ensureSpace: (neededHeight: number) => {
      if (ctx.y - neededHeight < ctx.bottomY) {
        if (ctx.pages.length < MAX_PAGES) {
          ctx.startNewPage();
        } else {
          ctx.overflowed = true;
        }
      }
    },
  };

  // Top-of-page-1 prominent banner (review/refer only), followed by formal title block.
  drawTopAlertBannerIfNeeded(ctx);
  drawTitleBlock(ctx);

  // Render active sections strictly in order, auto-numbering 1..N.
  let sectionNumber = 0;
  for (const section of REPORT_SECTIONS) {
    if (!section.shouldRender(ctx)) continue;
    sectionNumber += 1;
    section.render(ctx, sectionNumber);
    if (ctx.y < ctx.bottomY - 2) {
      ctx.overflowed = true;
    }
  }

  // Stamp mandatory letterhead and footer (with final Page X of Y) onto every page.
  const totalPages = ctx.pages.length;
  for (let i = 0; i < totalPages; i += 1) {
    drawPageLetterhead(ctx.pages[i], ctx);
    drawPageFooter(ctx.pages[i], ctx, i + 1, totalPages);
  }

  const bytes = await doc.save();
  return { bytes, pageCount: totalPages, overflowed: ctx.overflowed };
}

/**
 * Pure formal report builder running identically in both browser and Node.
 * Automatically tries progressively tighter trim levels (0 -> 4) if content
 * would exceed 2 A4 pages, never dropping disclaimers or core sections.
 */
export async function buildReportPdf(
  data: ReportData,
  assets: ReportAssets = {}
): Promise<Uint8Array> {
  const levels: TrimLevel[] = [0, 1, 2, 3, 4];
  let lastBytes: Uint8Array | null = null;

  for (const level of levels) {
    const attempt = await renderAttempt(data, assets, level);
    lastBytes = attempt.bytes;
    if (!attempt.overflowed && attempt.pageCount <= MAX_PAGES) {
      return attempt.bytes;
    }
  }

  // Reference check to keep unused import clean
  void REPORT_COPY.brandName;
  return lastBytes!;
}
