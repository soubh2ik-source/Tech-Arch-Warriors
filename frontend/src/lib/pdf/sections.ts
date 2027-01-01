import { rgb, type PDFImage, type PDFPage, type PDFFont } from "pdf-lib";
import { REPORT_COPY } from "../../content/reportCopy";
import { sanitizePdfText, wrapTextToWidth } from "./sanitize";
import type { PdfDrawContext, PdfPalette, PdfSectionDefinition } from "./types";

/**
 * Single formal document palette (pure white page, near-black ink, navy rules/headings,
 * light gray table header shading, mid gray secondary text). No other colors are drawn.
 */
export const FORMAL_HEX = {
  white: "#FFFFFF",
  text: "#111111",
  navy: "#1F3A5F",
  headerShade: "#F3F4F6",
  muted: "#6B7280",
} as const;

export function createReportPalette(): PdfPalette {
  return {
    white: rgb(1, 1, 1),
    text: rgb(17 / 255, 17 / 255, 17 / 255),
    navy: rgb(31 / 255, 58 / 255, 95 / 255),
    headerShade: rgb(243 / 255, 244 / 255, 246 / 255),
    muted: rgb(107 / 255, 114 / 255, 128 / 255),
  };
}

function drawWrappedLines(
  page: PDFPage,
  lines: string[],
  x: number,
  topY: number,
  font: PDFFont,
  fontSize: number,
  lineHeight: number,
  color: ReturnType<typeof rgb>
): number {
  let cursor = topY;
  for (const line of lines) {
    if (line) {
      page.drawText(line, { x, y: cursor - fontSize, size: fontSize, font, color });
    }
    cursor -= lineHeight;
  }
  return cursor;
}

function sectionGap(ctx: PdfDrawContext): number {
  if (ctx.trimLevel >= 3) return 7;
  if (ctx.trimLevel >= 1) return 9;
  return 14;
}

/** 11 pt bold numbered heading with a thin navy rule beneath. */
function drawNumberedHeading(ctx: PdfDrawContext, number: number, title: string): void {
  const page = ctx.pages[ctx.pageIndex];
  const label = sanitizePdfText(`${number}. ${title}`);
  page.drawText(label, {
    x: ctx.marginX,
    y: ctx.y - 11,
    size: 11,
    font: ctx.fontBold,
    color: ctx.palette.navy,
  });
  page.drawLine({
    start: { x: ctx.marginX, y: ctx.y - 14.5 },
    end: { x: ctx.marginX + ctx.contentWidth, y: ctx.y - 14.5 },
    thickness: 0.75,
    color: ctx.palette.navy,
  });
  ctx.y -= ctx.trimLevel >= 2 ? 18 : 21;
}

function drawThinBlackBar(
  page: PDFPage,
  x: number,
  yBottom: number,
  width: number,
  height: number,
  fraction: number,
  palette: PdfPalette
): void {
  const clamped = Math.max(0, Math.min(1, Number.isFinite(fraction) ? fraction : 0));
  page.drawRectangle({
    x,
    y: yBottom,
    width,
    height,
    color: palette.headerShade,
    borderColor: palette.muted,
    borderWidth: 0.4,
  });
  if (clamped > 0) {
    page.drawRectangle({
      x,
      y: yBottom,
      width: Math.max(1.5, width * clamped),
      height,
      color: palette.text,
    });
  }
}

function drawFramedImage(
  page: PDFPage,
  image: PDFImage | null,
  boxX: number,
  boxBottomY: number,
  boxW: number,
  boxH: number,
  palette: PdfPalette,
  fontRegular: PDFFont
): void {
  page.drawRectangle({
    x: boxX,
    y: boxBottomY,
    width: boxW,
    height: boxH,
    color: palette.white,
    borderColor: palette.muted,
    borderWidth: 0.6,
  });

  if (!image) {
    const msgLines = wrapTextToWidth(REPORT_COPY.scan.scanMissingFallback, fontRegular, 8.8, boxW - 24);
    const totalH = msgLines.length * 12;
    let ly = boxBottomY + boxH / 2 + totalH / 2;
    for (const line of msgLines) {
      const w = fontRegular.widthOfTextAtSize(line, 8.8);
      page.drawText(line, {
        x: boxX + (boxW - w) / 2,
        y: ly - 8.8,
        size: 8.8,
        font: fontRegular,
        color: palette.muted,
      });
      ly -= 12;
    }
    return;
  }

  const pad = 4;
  const availW = Math.max(10, boxW - pad * 2);
  const availH = Math.max(10, boxH - pad * 2);
  const scale = Math.min(availW / image.width, availH / image.height);
  const drawW = image.width * scale;
  const drawH = image.height * scale;
  page.drawImage(image, {
    x: boxX + (boxW - drawW) / 2,
    y: boxBottomY + (boxH - drawH) / 2,
    width: drawW,
    height: drawH,
  });
}

/**
 * Formal letterhead rendered at the top of EVERY page (inside 20 mm margins).
 */
export function drawPageLetterhead(page: PDFPage, ctx: PdfDrawContext): void {
  const { palette, fontBold, fontRegular, marginX, contentWidth, pageHeight, data } = ctx;
  const top = pageHeight - 56.69;
  const ruleY = top - 62;

  // Left: PulmoAI logo + name + subtitle
  let textX = marginX;
  if (ctx.embeddedLogo) {
    const logoSize = 32;
    const scale = Math.min(logoSize / ctx.embeddedLogo.width, logoSize / ctx.embeddedLogo.height);
    const lw = ctx.embeddedLogo.width * scale;
    const lh = ctx.embeddedLogo.height * scale;
    page.drawImage(ctx.embeddedLogo, {
      x: marginX + (logoSize - lw) / 2,
      y: top - 44 + (logoSize - lh) / 2,
      width: lw,
      height: lh,
    });
    textX = marginX + logoSize + 9;
  }

  page.drawText(sanitizePdfText(REPORT_COPY.brandName), {
    x: textX,
    y: top - 24,
    size: 13.5,
    font: fontBold,
    color: palette.navy,
  });
  page.drawText(sanitizePdfText(REPORT_COPY.letterheadSubtitle), {
    x: textX,
    y: top - 37,
    size: 8.6,
    font: fontRegular,
    color: palette.muted,
  });

  // Right: bordered details table
  const tableW = 224;
  const labelW = 68;
  const rowH = 13.5;
  const rows: Array<[string, string]> = [
    [REPORT_COPY.reportNoLabel, sanitizePdfText(data.reportId)],
    [REPORT_COPY.generatedLabel, sanitizePdfText(data.generatedAtDisplay)],
    [REPORT_COPY.reportTypeLabel, sanitizePdfText(REPORT_COPY.reportTypeValue)],
    [REPORT_COPY.toolVersionLabel, sanitizePdfText(data.modelVersion || REPORT_COPY.toolDetails.modelVersionFallback)],
  ];
  const tableX = marginX + contentWidth - tableW;
  let ry = top - 1;

  for (let i = 0; i < rows.length; i += 1) {
    const [k, v] = rows[i];
    const bottom = ry - rowH;
    page.drawRectangle({
      x: tableX,
      y: bottom,
      width: labelW,
      height: rowH,
      color: palette.headerShade,
      borderColor: palette.muted,
      borderWidth: 0.45,
    });
    page.drawRectangle({
      x: tableX + labelW,
      y: bottom,
      width: tableW - labelW,
      height: rowH,
      color: palette.white,
      borderColor: palette.muted,
      borderWidth: 0.45,
    });
    page.drawText(sanitizePdfText(k), {
      x: tableX + 4,
      y: bottom + 4,
      size: 7.2,
      font: fontBold,
      color: palette.text,
    });
    const clippedVal = wrapTextToWidth(v, i === 0 ? fontBold : fontRegular, 7.2, tableW - labelW - 8)[0] ?? v;
    page.drawText(clippedVal, {
      x: tableX + labelW + 4,
      y: bottom + 4,
      size: 7.2,
      font: i === 0 ? fontBold : fontRegular,
      color: palette.text,
    });
    ry = bottom;
  }

  // Thin navy rule across full content width beneath letterhead
  page.drawLine({
    start: { x: marginX, y: ruleY },
    end: { x: marginX + contentWidth, y: ruleY },
    thickness: 1.1,
    color: palette.navy,
  });
}

/**
 * Mandatory footer rendered on EVERY page (inside 20 mm margins; cannot be disabled).
 */
export function drawPageFooter(
  page: PDFPage,
  ctx: PdfDrawContext,
  pageNumber: number,
  totalPages: number
): void {
  const { palette, fontRegular, fontBold, marginX, contentWidth, data } = ctx;
  const rightEdge = marginX + contentWidth;
  const ruleY = 82;

  page.drawLine({
    start: { x: marginX, y: ruleY },
    end: { x: rightEdge, y: ruleY },
    thickness: 0.75,
    color: palette.navy,
  });

  const disclaimerLines = wrapTextToWidth(REPORT_COPY.footerDisclaimer, fontRegular, 7.5, contentWidth);
  let fy = ruleY - 5;
  for (const line of disclaimerLines) {
    page.drawText(line, {
      x: marginX,
      y: fy - 7.5,
      size: 7.5,
      font: fontRegular,
      color: palette.text,
    });
    fy -= 9.5;
  }

  const metaLine = `${REPORT_COPY.reportNoLabel} ${sanitizePdfText(data.reportId)} | Page ${pageNumber} of ${totalPages}`;
  const metaW = fontBold.widthOfTextAtSize(metaLine, 7.5);
  page.drawText(metaLine, {
    x: rightEdge - metaW,
    y: 57.5,
    size: 7.5,
    font: fontBold,
    color: palette.muted,
  });
}

/**
 * Prominent top-of-page-1 banner for review_recommended / refer_to_radiologist.
 * Placed ABOVE the title block; relies on border weight, uppercase bold text, and plain label.
 */
export function drawTopAlertBannerIfNeeded(ctx: PdfDrawContext): void {
  const conf = ctx.display.confidence;
  if (!conf) return;
  if (conf.triageState !== "refer_to_radiologist" && conf.triageState !== "review_recommended") {
    return;
  }

  const isRefer = conf.triageState === "refer_to_radiologist";
  const banner = isRefer
    ? REPORT_COPY.triageBanners.refer_to_radiologist
    : REPORT_COPY.triageBanners.review_recommended;

  const padX = 11;
  const innerW = ctx.contentWidth - padX * 2;
  const titleSize = isRefer ? 11.5 : 10.5;
  const bodySize = 9;
  const titleLines = wrapTextToWidth(banner.title, ctx.fontBold, titleSize, innerW);
  const bodyLines = wrapTextToWidth(banner.body, ctx.fontRegular, bodySize, innerW);

  let top3Lines: string[] = [];
  if (isRefer && conf.overallTop3.length > 0) {
    const ranked = conf.overallTop3
      .map((item, i) => `${i + 1}. ${sanitizePdfText(item.className)} (${item.percentText})`)
      .join("   |   ");
    top3Lines = wrapTextToWidth(`Top 3 model scores: ${ranked}`, ctx.fontRegular, 8.4, innerW);
  }

  const boxH =
    14 +
    titleLines.length * (titleSize + 3.5) +
    bodyLines.length * 12 +
    (top3Lines.length > 0 ? 4 + top3Lines.length * 11 : 0);

  const page = ctx.pages[ctx.pageIndex];
  const boxBottom = ctx.y - boxH;
  page.drawRectangle({
    x: ctx.marginX,
    y: boxBottom,
    width: ctx.contentWidth,
    height: boxH,
    color: ctx.palette.white,
    borderColor: ctx.palette.text,
    borderWidth: isRefer ? 2.1 : 1.5,
  });

  let cy = ctx.y - 8;
  cy = drawWrappedLines(page, titleLines, ctx.marginX + padX, cy, ctx.fontBold, titleSize, titleSize + 3.5, ctx.palette.text);
  cy = drawWrappedLines(page, bodyLines, ctx.marginX + padX, cy, ctx.fontRegular, bodySize, 12, ctx.palette.text);
  if (top3Lines.length > 0) {
    cy -= 3;
    drawWrappedLines(page, top3Lines, ctx.marginX + padX, cy, ctx.fontRegular, 8.4, 11, ctx.palette.muted);
  }

  ctx.y = boxBottom - (ctx.trimLevel >= 3 ? 7 : 12);
}

/** Page 1 title block (16 pt bold title + subtitle). */
export function drawTitleBlock(ctx: PdfDrawContext): void {
  const page = ctx.pages[ctx.pageIndex];
  const titleLines = wrapTextToWidth(REPORT_COPY.reportTitle, ctx.fontBold, 16, ctx.contentWidth);
  ctx.y = drawWrappedLines(page, titleLines, ctx.marginX, ctx.y, ctx.fontBold, 16, 19, ctx.palette.text);
  const subLines = wrapTextToWidth(REPORT_COPY.reportSubtitle, ctx.fontRegular, 9.5, ctx.contentWidth);
  ctx.y = drawWrappedLines(page, subLines, ctx.marginX, ctx.y, ctx.fontRegular, 9.5, 12.5, ctx.palette.muted);
  ctx.y -= ctx.trimLevel >= 3 ? 5 : 10;
}

function formatImageSizeText(ctx: PdfDrawContext): string {
  const asset = ctx.assets.scanImage;
  if (!asset) return REPORT_COPY.scanDetails.imageSizeUnknown;
  const w = asset.originalWidth ?? asset.width;
  const h = asset.originalHeight ?? asset.height;
  return `${w} x ${h} pixels${asset.resized ? REPORT_COPY.scanDetails.resizedSuffix : ""}`;
}

/**
 * Modular, auto-numbered sections.
 * To add a new feature section, append one entry to REPORT_SECTIONS.
 * Sections whose shouldRender returns false are skipped and all subsequent
 * sections automatically renumber sequentially (1, 2, 3...).
 */
export const REPORT_SECTIONS: PdfSectionDefinition[] = [
  {
    key: "scanDetails",
    shouldRender: () => true,
    render: (ctx, sectionNumber) => {
      const { palette, fontBold, fontRegular, marginX, contentWidth } = ctx;
      const scanCheckText =
        ctx.display.scanCheckPassed === true
          ? REPORT_COPY.scanDetails.scanCheckPassed
          : ctx.display.scanCheckPassed === false
            ? REPORT_COPY.scanDetails.scanCheckFlagged
            : REPORT_COPY.scanDetails.scanCheckUnavailable;

      const rows: Array<[string, string]> = [];
      if (ctx.data.caseLabel) {
        rows.push([REPORT_COPY.scanDetails.caseLabelRow, sanitizePdfText(ctx.data.caseLabel)]);
      }
      rows.push([REPORT_COPY.scanDetails.imageTypeRow, REPORT_COPY.scanDetails.imageTypeValue]);
      rows.push([REPORT_COPY.scanDetails.imageSizeRow, formatImageSizeText(ctx)]);
      rows.push([REPORT_COPY.scanDetails.scanCheckRow, scanCheckText]);

      const labelW = 148;
      const valW = contentWidth - labelW;
      const rowLayouts = rows.map(([k, v]) => {
        const kLines = wrapTextToWidth(k, fontBold, 9, labelW - 14);
        const vLines = wrapTextToWidth(v, fontRegular, 9, valW - 14);
        const minRow = ctx.trimLevel >= 2 ? 15.5 : 19;
        const lh = ctx.trimLevel >= 2 ? 11 : 12;
        const h = Math.max(minRow, Math.max(kLines.length, vLines.length) * lh + 5);
        return { kLines, vLines, h, lh };
      });
      const totalTableH = rowLayouts.reduce((acc, r) => acc + r.h, 0);

      // Include standalone Figure 1 right below Scan details ONLY when there is no heatmap section.
      const showStandaloneFig = !ctx.hasHeatmapSection;
      const figBoxH = ctx.trimLevel >= 1 ? 132 : 148;
      const figExtraH = showStandaloneFig ? 10 + figBoxH + 14 : 0;

      ctx.ensureSpace(22 + totalTableH + figExtraH + sectionGap(ctx));
      drawNumberedHeading(ctx, sectionNumber, REPORT_COPY.sectionTitles.scanDetails);

      const page = ctx.pages[ctx.pageIndex];
      let ry = ctx.y;
      for (const row of rowLayouts) {
        const bottom = ry - row.h;
        page.drawRectangle({
          x: marginX,
          y: bottom,
          width: labelW,
          height: row.h,
          color: palette.headerShade,
          borderColor: palette.muted,
          borderWidth: 0.5,
        });
        page.drawRectangle({
          x: marginX + labelW,
          y: bottom,
          width: valW,
          height: row.h,
          color: palette.white,
          borderColor: palette.muted,
          borderWidth: 0.5,
        });
        drawWrappedLines(page, row.kLines, marginX + 7, ry - 3, fontBold, 9, row.lh, palette.text);
        drawWrappedLines(page, row.vLines, marginX + labelW + 7, ry - 3, fontRegular, 9, row.lh, palette.text);
        ry = bottom;
      }
      ctx.y = ry;

      if (showStandaloneFig) {
        ctx.y -= 10;
        const figW = Math.min(220, contentWidth);
        const figX = marginX + (contentWidth - figW) / 2;
        const figBottom = ctx.y - figBoxH;
        drawFramedImage(page, ctx.embeddedScan, figX, figBottom, figW, figBoxH, palette, fontRegular);
        const cap = ctx.assets.scanImage?.resized
          ? `${REPORT_COPY.scan.figure1Caption} ${REPORT_COPY.scan.figure1ResizedNote}`
          : REPORT_COPY.scan.figure1Caption;
        const capW = fontRegular.widthOfTextAtSize(cap, 8.2);
        page.drawText(cap, {
          x: figX + (figW - capW) / 2,
          y: figBottom - 11,
          size: 8.2,
          font: fontRegular,
          color: palette.muted,
        });
        ctx.y = figBottom - 14;
      }

      ctx.y -= sectionGap(ctx);
    },
  },
  {
    key: "resultSummary",
    shouldRender: () => true,
    render: (ctx, sectionNumber) => {
      const { display, palette, fontBold, fontRegular, marginX, contentWidth } = ctx;
      const conf = display.confidence;
      const isRefer = conf?.triageState === "refer_to_radiologist";
      const isReview = conf?.triageState === "review_recommended";
      const isConfident = conf?.triageState === "confident";

      const foundLabel = isRefer ? REPORT_COPY.summary.leadingLabel : REPORT_COPY.summary.foundLabel;
      const foundNote = display.isMalignant
        ? REPORT_COPY.summary.malignantFindingNote
        : REPORT_COPY.summary.normalFindingNote;

      const sureValue =
        conf && conf.triageState !== "unavailable" && conf.detectionLevelLabel && conf.detectionPercentText
          ? `${conf.detectionLevelLabel} (${conf.detectionPercentText} adjusted detection score)`
          : conf && conf.triageState === "unavailable"
            ? `${REPORT_COPY.summary.confidenceUnavailableValue} (${display.topScorePercentText} ${REPORT_COPY.summary.modelScoreSuffix})`
            : `${display.topScorePercentText} ${REPORT_COPY.summary.modelScoreSuffix}`;

      const nextStep = isRefer
        ? REPORT_COPY.summary.nextStepRefer
        : isReview
          ? REPORT_COPY.summary.nextStepReview
          : isConfident
            ? REPORT_COPY.summary.nextStepConfident
            : REPORT_COPY.summary.nextStepFallback;

      const padX = 11;
      const labelW = 136;
      const labelMaxW = labelW - 10;
      const valueX = marginX + padX + labelW;
      const valueW = contentWidth - padX * 2 - labelW;

      const statusLabel = conf
        ? (REPORT_COPY.triageBanners[conf.triageState] ?? REPORT_COPY.triageBanners.unavailable).label
        : null;

      const foundLabelLines = wrapTextToWidth(foundLabel, fontBold, 9.2, labelMaxW);
      const sureLabelLines = wrapTextToWidth(REPORT_COPY.summary.sureLabel, fontBold, 9.2, labelMaxW);
      const nextLabelLines = wrapTextToWidth(REPORT_COPY.summary.nextStepLabel, fontBold, 9.2, labelMaxW);

      const foundValLines = wrapTextToWidth(
        `${display.prediction} (${display.topScorePercentText} model score)`,
        isRefer ? fontRegular : fontBold,
        isRefer ? 9.5 : 10.5,
        valueW
      );
      const foundNoteLines = wrapTextToWidth(foundNote, fontRegular, ctx.trimLevel >= 3 ? 8.4 : 9, valueW);
      const sureLines = wrapTextToWidth(sureValue, fontBold, 9.2, valueW);
      const nextLines = wrapTextToWidth(nextStep, fontRegular, 9.2, valueW);

      const nLh = ctx.trimLevel >= 3 ? 10.6 : 12;
      const row1H = Math.max(
        foundLabelLines.length * 12,
        foundValLines.length * (isRefer ? 12 : 13.5) + foundNoteLines.length * nLh
      );
      const row2H = Math.max(sureLabelLines.length * 11.5, sureLines.length * 11.5);
      const row3H = Math.max(nextLabelLines.length * 11.5, nextLines.length * 11.5);
      const statusH = statusLabel ? (ctx.trimLevel >= 3 ? 12.5 : 15) : 0;

      const boxH = (ctx.trimLevel >= 3 ? 10 : 14) + statusH + row1H + 4 + row2H + 4 + row3H + 4;
      ctx.ensureSpace(22 + boxH + sectionGap(ctx));
      drawNumberedHeading(ctx, sectionNumber, REPORT_COPY.sectionTitles.resultSummary);

      const page = ctx.pages[ctx.pageIndex];
      const boxBottom = ctx.y - boxH;

      page.drawRectangle({
        x: marginX,
        y: boxBottom,
        width: contentWidth,
        height: boxH,
        color: palette.white,
        borderColor: palette.text,
        borderWidth: isRefer || isReview ? 1.5 : 0.85,
      });

      let ry = ctx.y - 8;
      if (statusLabel) {
        page.drawText(sanitizePdfText(`Status: ${statusLabel}`), {
          x: marginX + padX,
          y: ry - 8.5,
          size: 8.5,
          font: fontBold,
          color: palette.navy,
        });
        ry -= statusH;
      }

      drawWrappedLines(page, foundLabelLines, marginX + padX, ry, fontBold, 9.2, 12, palette.muted);
      const afterTitle = drawWrappedLines(
        page,
        foundValLines,
        valueX,
        ry,
        isRefer ? fontRegular : fontBold,
        isRefer ? 9.5 : 10.5,
        isRefer ? 12 : 13.5,
        palette.text
      );
      drawWrappedLines(page, foundNoteLines, valueX, afterTitle, fontRegular, ctx.trimLevel >= 3 ? 8.4 : 9, nLh, palette.muted);
      ry -= row1H + 4;

      drawWrappedLines(page, sureLabelLines, marginX + padX, ry, fontBold, 9.2, 11.5, palette.muted);
      drawWrappedLines(page, sureLines, valueX, ry, fontBold, 9.2, 11.5, palette.text);
      ry -= row2H + 4;

      drawWrappedLines(page, nextLabelLines, marginX + padX, ry, fontBold, 9.2, 11.5, palette.muted);
      drawWrappedLines(page, nextLines, valueX, ry, fontRegular, 9.2, 11.5, palette.text);

      ctx.y = boxBottom - sectionGap(ctx);
    },
  },
  {
    key: "modelScores",
    shouldRender: (ctx) => ctx.display.probabilities.length > 0,
    render: (ctx, sectionNumber) => {
      const { display, palette, fontBold, fontRegular, marginX, contentWidth } = ctx;
      const subLines = wrapTextToWidth(REPORT_COPY.scores.subtitle, fontRegular, 8.8, contentWidth);
      const headerH = ctx.trimLevel >= 2 ? 16 : 19;
      const rowH = ctx.trimLevel >= 2 ? 16.5 : 20;
      const totalH = 22 + subLines.length * 11.5 + 4 + headerH + display.probabilities.length * rowH;

      ctx.ensureSpace(totalH + sectionGap(ctx));
      drawNumberedHeading(ctx, sectionNumber, REPORT_COPY.sectionTitles.modelScores);

      const page = ctx.pages[ctx.pageIndex];
      ctx.y = drawWrappedLines(page, subLines, marginX, ctx.y, fontRegular, 8.8, 11.5, palette.muted);
      ctx.y -= 4;

      const colClassW = 216;
      const colScoreW = 74;
      const colBarW = contentWidth - colClassW - colScoreW;

      // Header row shaded #F3F4F6
      const thBottom = ctx.y - headerH;
      page.drawRectangle({
        x: marginX,
        y: thBottom,
        width: contentWidth,
        height: headerH,
        color: palette.headerShade,
        borderColor: palette.muted,
        borderWidth: 0.55,
      });
      page.drawText(REPORT_COPY.scores.columnClass, { x: marginX + 7, y: thBottom + 6, size: 9, font: fontBold, color: palette.text });
      page.drawText(REPORT_COPY.scores.columnScore, { x: marginX + colClassW + 7, y: thBottom + 6, size: 9, font: fontBold, color: palette.text });
      page.drawText(REPORT_COPY.scores.columnBar, { x: marginX + colClassW + colScoreW + 7, y: thBottom + 6, size: 9, font: fontBold, color: palette.text });

      let ry = thBottom;
      for (const row of display.probabilities) {
        const bottom = ry - rowH;
        // Ruled cells (pure white background)
        page.drawRectangle({ x: marginX, y: bottom, width: colClassW, height: rowH, color: palette.white, borderColor: palette.muted, borderWidth: 0.45 });
        page.drawRectangle({ x: marginX + colClassW, y: bottom, width: colScoreW, height: rowH, color: palette.white, borderColor: palette.muted, borderWidth: 0.45 });
        page.drawRectangle({ x: marginX + colClassW + colScoreW, y: bottom, width: colBarW, height: rowH, color: palette.white, borderColor: palette.muted, borderWidth: 0.45 });

        const labelText = row.isTop
          ? `${sanitizePdfText(row.label)} ${REPORT_COPY.scores.leadingMarker}`
          : sanitizePdfText(row.label);
        const clipped = wrapTextToWidth(labelText, row.isTop ? fontBold : fontRegular, 9, colClassW - 14)[0] ?? labelText;

        page.drawText(clipped, {
          x: marginX + 7,
          y: bottom + 6.5,
          size: 9,
          font: row.isTop ? fontBold : fontRegular,
          color: palette.text,
        });
        page.drawText(row.scorePercentText, {
          x: marginX + colClassW + 7,
          y: bottom + 6.5,
          size: 9,
          font: row.isTop ? fontBold : fontRegular,
          color: palette.text,
        });
        drawThinBlackBar(page, marginX + colClassW + colScoreW + 7, bottom + 7, colBarW - 14, 6, row.probability, palette);
        ry = bottom;
      }

      ctx.y = ry - sectionGap(ctx);
    },
  },
  {
    key: "confidenceDetails",
    shouldRender: (ctx) => ctx.display.confidence !== null,
    render: (ctx, sectionNumber) => {
      const conf = ctx.display.confidence!;
      const { palette, fontBold, fontRegular, marginX, contentWidth } = ctx;

      if (conf.triageState === "unavailable" || !conf.detectionPercentText) {
        const lines = wrapTextToWidth(REPORT_COPY.confidence.unavailableNote, fontRegular, 9.2, contentWidth - 18);
        const boxH = 14 + lines.length * 12.5;
        ctx.ensureSpace(22 + boxH + sectionGap(ctx));
        drawNumberedHeading(ctx, sectionNumber, REPORT_COPY.sectionTitles.confidence);
        const page = ctx.pages[ctx.pageIndex];
        page.drawRectangle({ x: marginX, y: ctx.y - boxH, width: contentWidth, height: boxH, color: palette.white, borderColor: palette.muted, borderWidth: 0.6 });
        drawWrappedLines(page, lines, marginX + 9, ctx.y - 7, fontRegular, 9.2, 12.5, palette.muted);
        ctx.y -= boxH + sectionGap(ctx);
        return;
      }

      const maxReasons = ctx.trimLevel >= 3 ? 2 : ctx.trimLevel >= 2 ? 4 : 8;
      const shownReasons = conf.reasons.slice(0, maxReasons);
      const hiddenCount = Math.max(0, conf.reasons.length - shownReasons.length);

      const kvRows: Array<[string, string]> = [
        [
          REPORT_COPY.confidence.detectionLabel,
          `${conf.detectionLevelLabel} (${conf.detectionPercentText} adjusted score for ${sanitizePdfText(conf.detectionLabel || "leading group")})`,
        ],
        [
          REPORT_COPY.confidence.subtypeLabel,
          conf.subtypeApplicable
            ? `${conf.subtypeLevelLabel || "Low"}${conf.subtypeTop1PercentText ? ` (${conf.subtypeTop1PercentText} top share among cancer types)` : ""}`
            : REPORT_COPY.confidence.subtypeNotApplicable,
        ],
      ];
      if (conf.membersAgree !== null && conf.membersTotal !== null) {
        kvRows.push([
          REPORT_COPY.confidence.agreementLabel,
          REPORT_COPY.confidence.modelsAgreeTemplate(conf.membersAgree, conf.membersTotal),
        ]);
      }
      if (conf.ttaViewsAgree !== null && conf.ttaViewsTotal !== null) {
        kvRows.push([
          REPORT_COPY.confidence.viewsLabel,
          REPORT_COPY.confidence.viewsAgreeTemplate(conf.ttaViewsAgree, conf.ttaViewsTotal),
        ]);
      }
      if (conf.gatekeeperCosineText !== null) {
        kvRows.push([
          REPORT_COPY.confidence.scanMatchLabel,
          `${conf.gatekeeperCosineText} (similarity score)`,
        ]);
      }

      const labelW = 148;
      const valW = contentWidth - labelW;
      const rowLayouts = kvRows.map(([k, v]) => {
        const kLines = wrapTextToWidth(k, fontBold, 9, labelW - 14);
        const vLines = wrapTextToWidth(v, fontRegular, 9, valW - 14);
        const minRow = ctx.trimLevel >= 2 ? 15 : 18;
        const lh = ctx.trimLevel >= 2 ? 10.5 : 12;
        return { kLines, vLines, h: Math.max(minRow, Math.max(kLines.length, vLines.length) * lh + 4), lh };
      });
      const tableH = rowLayouts.reduce((a, r) => a + r.h, 0);

      const reasonLines =
        shownReasons.length > 0
          ? shownReasons.flatMap((r) => wrapTextToWidth(`- ${sanitizePdfText(r.text)}`, fontRegular, 9, contentWidth - 14))
          : wrapTextToWidth(REPORT_COPY.confidence.noReasonsText, fontRegular, 9, contentWidth - 10);
      if (hiddenCount > 0) {
        reasonLines.push(REPORT_COPY.confidence.moreReasonsTemplate(hiddenCount));
      }
      const reasonsH = 14 + reasonLines.length * 12;

      ctx.ensureSpace(22 + tableH + 6 + reasonsH + sectionGap(ctx));
      drawNumberedHeading(ctx, sectionNumber, REPORT_COPY.sectionTitles.confidence);

      const page = ctx.pages[ctx.pageIndex];
      let ry = ctx.y;
      for (const row of rowLayouts) {
        const bottom = ry - row.h;
        page.drawRectangle({ x: marginX, y: bottom, width: labelW, height: row.h, color: palette.headerShade, borderColor: palette.muted, borderWidth: 0.45 });
        page.drawRectangle({ x: marginX + labelW, y: bottom, width: valW, height: row.h, color: palette.white, borderColor: palette.muted, borderWidth: 0.45 });
        drawWrappedLines(page, row.kLines, marginX + 7, ry - 3, fontBold, 9, row.lh, palette.text);
        drawWrappedLines(page, row.vLines, marginX + labelW + 7, ry - 3, fontRegular, 9, row.lh, palette.text);
        ry = bottom;
      }

      ry -= 7;
      page.drawText(REPORT_COPY.confidence.reasonsHeading, { x: marginX, y: ry - 9, size: 9, font: fontBold, color: palette.navy });
      ry -= 13;
      ry = drawWrappedLines(page, reasonLines, marginX + 4, ry, fontRegular, 9, 12, palette.text);
      ctx.y = ry - sectionGap(ctx);
    },
  },
  {
    key: "possibleResults",
    shouldRender: (ctx) => ctx.display.predictionSet !== null,
    render: (ctx, sectionNumber) => {
      const ps = ctx.display.predictionSet!;
      const { palette, fontBold, fontRegular, marginX, contentWidth } = ctx;
      const innerW = contentWidth - 20;

      const lead =
        ps.summaryCode === "DETECTION_UNSURE"
          ? REPORT_COPY.possibleResults.headingDetUnsure
          : ps.summaryCode === "CANCER_TYPE_UNSURE"
            ? REPORT_COPY.possibleResults.headingTypeUnsure
            : REPORT_COPY.possibleResults.headingSingle;
      const statusText =
        ps.summaryCode === "DETECTION_UNSURE"
          ? REPORT_COPY.possibleResults.statusDetUnsure
          : ps.summaryCode === "CANCER_TYPE_UNSURE"
            ? REPORT_COPY.possibleResults.statusTypeUnsure
            : REPORT_COPY.possibleResults.statusSingle;

      const classLine = ps.classes.map((c) => sanitizePdfText(c)).join("  |  ");
      const leadLines = wrapTextToWidth(`${statusText}: ${lead}`, fontBold, 9, innerW);
      const clsLines = wrapTextToWidth(classLine, fontBold, 9.2, innerW);
      const extraLines: string[] = [];
      if (ps.measuredPctText !== null) {
        extraLines.push(
          ...wrapTextToWidth(
            REPORT_COPY.possibleResults.measuredTemplate(ps.measuredPctText, ps.goalPctText),
            fontRegular,
            8.4,
            innerW
          )
        );
      }
      if (ps.belowTargetBeyondError && ps.rangeText) {
        extraLines.push(
          ...wrapTextToWidth(
            `This fell short of the ${ps.goalPctText}% goal on unseen test scans (${ps.rangeText}).`,
            fontBold,
            8.3,
            innerW
          )
        );
      }
      if (ps.belowTargetClassesBeyondError.length > 0) {
        extraLines.push(
          ...wrapTextToWidth(
            `Below the ${ps.goalPctText}% goal on unseen test scans: ${ps.belowTargetClassesBeyondError.join(", ")}.`,
            fontBold,
            8.2,
            innerW
          )
        );
      }
      if (ps.smallSampleFlag) {
        extraLines.push(
          ...wrapTextToWidth(REPORT_COPY.possibleResults.smallSampleNote, fontRegular, 8.2, innerW)
        );
      }
      extraLines.push(
        ...wrapTextToWidth(REPORT_COPY.possibleResults.caveat, fontRegular, 8.1, innerW)
      );

      const boxH = 12 + leadLines.length * 11.5 + 2 + clsLines.length * 12 + 4 + extraLines.length * 10.6;
      ctx.ensureSpace(22 + boxH + sectionGap(ctx));
      drawNumberedHeading(ctx, sectionNumber, REPORT_COPY.sectionTitles.possibleResults);

      const page = ctx.pages[ctx.pageIndex];
      const boxBottom = ctx.y - boxH;
      page.drawRectangle({
        x: marginX,
        y: boxBottom,
        width: contentWidth,
        height: boxH,
        color: palette.white,
        borderColor: ps.summaryCode === "DETECTION_UNSURE" ? palette.text : palette.muted,
        borderWidth: ps.summaryCode === "DETECTION_UNSURE" ? 1.5 : 0.75,
      });

      let cy = ctx.y - 7;
      cy = drawWrappedLines(page, leadLines, marginX + 10, cy, fontBold, 9, 11.5, palette.navy);
      cy -= 2;
      cy = drawWrappedLines(page, clsLines, marginX + 10, cy, fontBold, 9.2, 12, palette.text);
      cy -= 3;
      drawWrappedLines(page, extraLines, marginX + 10, cy, fontRegular, 8.2, 10.6, palette.muted);
      ctx.y = boxBottom - sectionGap(ctx);
    },
  },
  {
    key: "cutoffView",
    shouldRender: (ctx) => ctx.display.cutoffInfo !== null,
    render: (ctx, sectionNumber) => {
      const ci = ctx.display.cutoffInfo!;
      const { palette, fontBold, fontRegular, marginX, contentWidth } = ctx;
      const rows: Array<[string, string]> = [
        [REPORT_COPY.cutoffView.cutoffRow, `${ci.cutoffUsed.toFixed(2)} (preview only; default is 0.50)`],
        [REPORT_COPY.cutoffView.standardCutoffRow, sanitizePdfText(ci.standardResult)],
        [REPORT_COPY.cutoffView.customResultRow, sanitizePdfText(ci.customResult)],
      ];
      if (ci.ratesLine) {
        rows.push([REPORT_COPY.cutoffView.ratesRow, sanitizePdfText(ci.ratesLine)]);
      }
      const labelW = 160;
      const valW = contentWidth - labelW;
      const layouts = rows.map(([k, v]) => {
        const kl = wrapTextToWidth(k, fontBold, 8.6, labelW - 12);
        const vl = wrapTextToWidth(v, fontRegular, 8.6, valW - 12);
        return { kl, vl, h: Math.max(16, Math.max(kl.length, vl.length) * 11 + 4) };
      });
      const noteText = ci.flippedToNormal
        ? REPORT_COPY.cutoffView.flipCaution
        : REPORT_COPY.cutoffView.customNote;
      const noteLines = wrapTextToWidth(noteText, ci.flippedToNormal ? fontBold : fontRegular, 8.4, contentWidth - 12);
      const totalH = 22 + layouts.reduce((a, r) => a + r.h, 0) + 6 + noteLines.length * 10.8;

      ctx.ensureSpace(totalH + sectionGap(ctx));
      drawNumberedHeading(ctx, sectionNumber, REPORT_COPY.sectionTitles.cutoffView);
      const page = ctx.pages[ctx.pageIndex];
      let ry = ctx.y;
      for (const r of layouts) {
        const bottom = ry - r.h;
        page.drawRectangle({ x: marginX, y: bottom, width: labelW, height: r.h, color: palette.headerShade, borderColor: palette.muted, borderWidth: 0.45 });
        page.drawRectangle({ x: marginX + labelW, y: bottom, width: valW, height: r.h, color: palette.white, borderColor: palette.muted, borderWidth: 0.45 });
        drawWrappedLines(page, r.kl, marginX + 6, ry - 3, fontBold, 8.6, 11, palette.text);
        drawWrappedLines(page, r.vl, marginX + labelW + 6, ry - 3, fontRegular, 8.6, 11, palette.text);
        ry = bottom;
      }
      ry -= 5;
      ry = drawWrappedLines(page, noteLines, marginX + 4, ry, ci.flippedToNormal ? fontBold : fontRegular, 8.4, 10.8, palette.text);
      ctx.y = ry - sectionGap(ctx);
    },
  },
  {
    key: "heatmap",
    shouldRender: (ctx) => Boolean(ctx.display.heatmap && ctx.embeddedHeatmap),
    render: (ctx, sectionNumber) => {
      const hm = ctx.display.heatmap!;
      const { palette, fontBold, fontRegular, marginX, contentWidth } = ctx;
      const gap = 14;
      const halfW = (contentWidth - gap) / 2;
      const boxH = ctx.trimLevel >= 4 ? 100 : ctx.trimLevel >= 3 ? 114 : ctx.trimLevel >= 1 ? 132 : 162;

      const noteLines = [
        ...wrapTextToWidth(REPORT_COPY.scan.heatmapNote, fontBold, 8.8, contentWidth),
      ];
      if (ctx.trimLevel < 4) {
        const lungBit =
          hm.lungFocusQuality === "ok" && hm.lungFocusPercentText
            ? ` | ${REPORT_COPY.scan.heatmapLungFocusLabel}: ${hm.lungFocusPercentText} (lung area baseline ${hm.lungAreaBaselineText})`
            : "";
        const attr = `${REPORT_COPY.scan.heatmapAttributionPrefix} ${REPORT_COPY.scan.heatmapAttributionBody} Method: ${hm.methodLabel}. ${REPORT_COPY.scan.heatmapTargetLabel}: ${hm.targetClass} (${hm.targetProbabilityText})${lungBit}.`;
        noteLines.push(...wrapTextToWidth(attr, fontRegular, 8.2, contentWidth));
      }
      if (ctx.assets.scanImage?.resized || ctx.assets.heatmapImage?.resized) {
        noteLines.push(REPORT_COPY.scan.figure1ResizedNote);
      }

      const totalH = 22 + boxH + 14 + 4 + noteLines.length * 11;
      ctx.ensureSpace(totalH + sectionGap(ctx));
      drawNumberedHeading(ctx, sectionNumber, REPORT_COPY.sectionTitles.heatmap);

      const page = ctx.pages[ctx.pageIndex];
      const boxBottom = ctx.y - boxH;
      drawFramedImage(page, ctx.embeddedScan, marginX, boxBottom, halfW, boxH, palette, fontRegular);
      drawFramedImage(page, ctx.embeddedHeatmap, marginX + halfW + gap, boxBottom, halfW, boxH, palette, fontRegular);

      page.drawText(REPORT_COPY.scan.figure1Caption, { x: marginX, y: boxBottom - 11, size: 8.2, font: fontRegular, color: palette.muted });
      page.drawText(REPORT_COPY.scan.figure2Caption, { x: marginX + halfW + gap, y: boxBottom - 11, size: 8.2, font: fontRegular, color: palette.muted });

      const afterNotes = drawWrappedLines(page, noteLines, marginX, boxBottom - 18, fontRegular, 8.2, 11, palette.text);
      ctx.y = afterNotes - sectionGap(ctx);
    },
  },
  {
    key: "benignCheck",
    shouldRender: (ctx) => ctx.display.benign !== null,
    render: (ctx, sectionNumber) => {
      const b = ctx.display.benign!;
      const { palette, fontBold, fontRegular, marginX, contentWidth } = ctx;
      const innerW = contentWidth - 20;

      const agreementText =
        b.agreementWithMain === "conflict"
          ? REPORT_COPY.benign.agreementConflict
          : b.agreementWithMain === "consistent"
            ? REPORT_COPY.benign.agreementConsistent
            : REPORT_COPY.benign.agreementNotApplicable;

      const statusLines = wrapTextToWidth(
        `${REPORT_COPY.benign.statusLabel}: ${b.flagged ? REPORT_COPY.benign.flaggedText : REPORT_COPY.benign.notFlaggedText}  |  ${REPORT_COPY.benign.agreementLabel}: ${agreementText}`,
        fontBold,
        9,
        innerW
      );
      const conflictLines =
        b.agreementWithMain === "conflict"
          ? wrapTextToWidth(REPORT_COPY.benign.conflictWarning, fontBold, 8.8, innerW - 10)
          : [];
      const conflictH = conflictLines.length > 0 ? conflictLines.length * 11.5 + 8 : 0;

      const hospitalWord = b.hospitalCount === 1 ? "one hospital" : `${b.hospitalCount} hospitals`;
      const evidenceText =
        ctx.trimLevel >= 4
          ? `Tested on ${b.benignPatientsValidated} benign patients (${b.benignSlicesValidated} slices), ${hospitalWord}.`
          : `Tested on ${b.benignPatientsValidated} benign patients (${b.benignSlicesValidated} slices) from ${hospitalWord} (${sanitizePdfText(b.source)}).`;
      const evidenceLines = wrapTextToWidth(evidenceText, fontRegular, 8.4, innerW);
      const cautionLines = wrapTextToWidth(REPORT_COPY.benign.caution, fontBold, 8.4, innerW);

      const demoH = b.demo ? 15 : 0;
      const bRowH = ctx.trimLevel >= 2 ? 13.5 : 16;
      const tableH = bRowH + 3 * bRowH;
      const boxH =
        demoH +
        8 +
        statusLines.length * 12 +
        (conflictH > 0 ? conflictH + 5 : 0) +
        5 +
        11 +
        tableH +
        5 +
        evidenceLines.length * 11 +
        3 +
        cautionLines.length * 11 +
        10;

      ctx.ensureSpace(22 + boxH + sectionGap(ctx));
      drawNumberedHeading(ctx, sectionNumber, REPORT_COPY.sectionTitles.benign);

      const page = ctx.pages[ctx.pageIndex];
      const boxBottom = ctx.y - boxH;
      page.drawRectangle({
        x: marginX,
        y: boxBottom,
        width: contentWidth,
        height: boxH,
        color: palette.white,
        borderColor: palette.text,
        borderWidth: 0.85,
      });

      let cy = ctx.y;
      if (b.demo) {
        page.drawRectangle({
          x: marginX,
          y: cy - demoH,
          width: contentWidth,
          height: demoH,
          color: palette.headerShade,
          borderColor: palette.text,
          borderWidth: 0.85,
        });
        page.drawText(REPORT_COPY.benign.demoRibbon, {
          x: marginX + 10,
          y: cy - 11.5,
          size: 8,
          font: fontBold,
          color: palette.text,
        });
        cy -= demoH;
      }

      cy -= 7;
      cy = drawWrappedLines(page, statusLines, marginX + 10, cy, fontBold, 9, 12, palette.text);

      if (conflictLines.length > 0) {
        cy -= 4;
        const cbBottom = cy - conflictH;
        page.drawRectangle({
          x: marginX + 10,
          y: cbBottom,
          width: innerW,
          height: conflictH,
          color: palette.white,
          borderColor: palette.text,
          borderWidth: 1.5,
        });
        drawWrappedLines(page, conflictLines, marginX + 15, cy - 4, fontBold, 8.8, 11.5, palette.text);
        cy = cbBottom - 4;
      }

      cy -= 4;
      page.drawText(REPORT_COPY.benign.scoresHeading, { x: marginX + 10, y: cy - 8, size: 8.2, font: fontBold, color: palette.muted });
      cy -= 12;

      const c1 = 106;
      const c2 = 58;
      const c3 = innerW - c1 - c2;
      const thB = cy - bRowH;
      page.drawRectangle({ x: marginX + 10, y: thB, width: innerW, height: bRowH, color: palette.headerShade, borderColor: palette.muted, borderWidth: 0.45 });
      page.drawText(REPORT_COPY.benign.columnLabel, { x: marginX + 15, y: thB + 4, size: 8.3, font: fontBold, color: palette.text });
      page.drawText(REPORT_COPY.benign.columnScore, { x: marginX + 10 + c1 + 5, y: thB + 4, size: 8.3, font: fontBold, color: palette.text });
      page.drawText(REPORT_COPY.benign.columnBar, { x: marginX + 10 + c1 + c2 + 5, y: thB + 4, size: 8.3, font: fontBold, color: palette.text });
      cy = thB;

      const scoreRows = [
        { label: "Normal score", text: b.normalPercentText, val: parseFloat(b.normalPercentText) / 100 },
        { label: "Benign score", text: b.benignPercentText, val: parseFloat(b.benignPercentText) / 100 },
        { label: "Malignant score", text: b.malignantPercentText, val: parseFloat(b.malignantPercentText) / 100 },
      ];
      for (const r of scoreRows) {
        const rb = cy - bRowH;
        page.drawRectangle({ x: marginX + 10, y: rb, width: c1, height: bRowH, color: palette.white, borderColor: palette.muted, borderWidth: 0.4 });
        page.drawRectangle({ x: marginX + 10 + c1, y: rb, width: c2, height: bRowH, color: palette.white, borderColor: palette.muted, borderWidth: 0.4 });
        page.drawRectangle({ x: marginX + 10 + c1 + c2, y: rb, width: c3, height: bRowH, color: palette.white, borderColor: palette.muted, borderWidth: 0.4 });
        page.drawText(r.label, { x: marginX + 15, y: rb + 4, size: 8.4, font: r.label.startsWith("Benign") && b.flagged ? fontBold : fontRegular, color: palette.text });
        page.drawText(r.text, { x: marginX + 10 + c1 + 5, y: rb + 4, size: 8.4, font: fontBold, color: palette.text });
        drawThinBlackBar(page, marginX + 10 + c1 + c2 + 5, rb + 4, c3 - 10, 5.2, r.val, palette);
        cy = rb;
      }

      cy -= 5;
      cy = drawWrappedLines(page, evidenceLines, marginX + 10, cy, fontRegular, 8.4, 11, palette.muted);
      cy -= 2;
      drawWrappedLines(page, cautionLines, marginX + 10, cy, fontBold, 8.4, 11, palette.text);

      ctx.y = boxBottom - sectionGap(ctx);
    },
  },
  {
    key: "importantInfo",
    shouldRender: () => true,
    render: (ctx, sectionNumber) => {
      const { palette, fontBold, fontRegular, marginX, contentWidth } = ctx;
      const readList = ctx.trimLevel >= 2 ? REPORT_COPY.importantInfo.howToReadCompact : REPORT_COPY.importantInfo.howToReadFull;
      const limitList = ctx.trimLevel >= 2 ? REPORT_COPY.importantInfo.cannotTellCompact : REPORT_COPY.importantInfo.cannotTellFull;

      const fontSize = ctx.trimLevel >= 4 ? 8.3 : ctx.trimLevel >= 2 ? 8.8 : ctx.trimLevel >= 1 ? 9 : 9.5;
      const lh = ctx.trimLevel >= 4 ? 10.2 : ctx.trimLevel >= 2 ? 11.2 : ctx.trimLevel >= 1 ? 12 : 13;
      const readLines = readList.flatMap((b) => wrapTextToWidth(`- ${b}`, fontRegular, fontSize, contentWidth - 10));
      const limitLines = limitList.flatMap((b) => wrapTextToWidth(`- ${b}`, fontRegular, fontSize, contentWidth - 10));

      const totalH = 22 + 13 + readLines.length * lh + 6 + 13 + limitLines.length * lh;
      ctx.ensureSpace(totalH + sectionGap(ctx));
      drawNumberedHeading(ctx, sectionNumber, REPORT_COPY.sectionTitles.importantInfo);

      const page = ctx.pages[ctx.pageIndex];
      let cy = ctx.y;
      page.drawText(REPORT_COPY.importantInfo.howToReadHeading, { x: marginX, y: cy - 9.2, size: 9.2, font: fontBold, color: palette.text });
      cy -= 13;
      cy = drawWrappedLines(page, readLines, marginX + 4, cy, fontRegular, fontSize, lh, palette.text);
      cy -= 5;
      page.drawText(REPORT_COPY.importantInfo.cannotTellHeading, { x: marginX, y: cy - 9.2, size: 9.2, font: fontBold, color: palette.text });
      cy -= 13;
      cy = drawWrappedLines(page, limitLines, marginX + 4, cy, fontRegular, fontSize, lh, palette.text);
      ctx.y = cy - sectionGap(ctx);
    },
  },
  {
    key: "toolDetails",
    shouldRender: () => true,
    render: (ctx, sectionNumber) => {
      const { palette, fontBold, fontRegular, marginX, contentWidth, data } = ctx;
      const body = ctx.trimLevel >= 1 ? REPORT_COPY.toolDetails.bodyCompact : REPORT_COPY.toolDetails.bodyFull;
      const bodyLines = wrapTextToWidth(body, fontRegular, ctx.trimLevel >= 4 ? 8.5 : 9.2, contentWidth - 16);
      const versionText = sanitizePdfText(data.modelVersion || REPORT_COPY.toolDetails.modelVersionFallback);
      const meta = `${REPORT_COPY.toolDetails.modelVersionLabel}: ${versionText}   |   ${REPORT_COPY.toolDetails.reportTypeLabel}: ${REPORT_COPY.reportTypeValue}   |   ${REPORT_COPY.toolDetails.reportDateLabel}: ${sanitizePdfText(data.generatedAtDisplay)}`;
      const metaLines = wrapTextToWidth(meta, fontBold, ctx.trimLevel >= 4 ? 8 : 8.5, contentWidth - 16);
      const tLh = ctx.trimLevel >= 4 ? 10.5 : 12.5;
      const boxH = (ctx.trimLevel >= 4 ? 9 : 12) + bodyLines.length * tLh + 3 + metaLines.length * 10.5;

      ctx.ensureSpace(22 + boxH + sectionGap(ctx));
      drawNumberedHeading(ctx, sectionNumber, REPORT_COPY.sectionTitles.toolDetails);

      const page = ctx.pages[ctx.pageIndex];
      const boxBottom = ctx.y - boxH;
      page.drawRectangle({
        x: marginX,
        y: boxBottom,
        width: contentWidth,
        height: boxH,
        color: palette.white,
        borderColor: palette.muted,
        borderWidth: 0.5,
      });

      let cy = drawWrappedLines(page, bodyLines, marginX + 8, ctx.y - 5, fontRegular, ctx.trimLevel >= 4 ? 8.5 : 9.2, tLh, palette.text);
      cy -= 2;
      drawWrappedLines(page, metaLines, marginX + 8, cy, fontBold, ctx.trimLevel >= 4 ? 8 : 8.5, 10.5, palette.navy);
      ctx.y = boxBottom - sectionGap(ctx);
    },
  },
  {
    key: "reviewerNotes",
    shouldRender: (ctx) => ctx.data.includeReviewerNotes !== false,
    render: (ctx, sectionNumber) => {
      const { palette, fontRegular, marginX, contentWidth } = ctx;
      const fixedLines = wrapTextToWidth(REPORT_COPY.reviewerNotes.fixedText, fontRegular, 9, contentWidth - 18);
      const lineCount = ctx.trimLevel >= 4 ? 3 : ctx.trimLevel >= 2 ? 4 : REPORT_COPY.reviewerNotes.lineCount;
      const lineSpacing = ctx.trimLevel >= 4 ? 11.5 : ctx.trimLevel >= 2 ? 13.5 : 17;
      const boxH = 10 + fixedLines.length * 11.5 + lineCount * lineSpacing + 6;

      ctx.ensureSpace(22 + boxH + 4);
      drawNumberedHeading(ctx, sectionNumber, REPORT_COPY.sectionTitles.reviewerNotes);

      const page = ctx.pages[ctx.pageIndex];
      const boxBottom = ctx.y - boxH;
      page.drawRectangle({
        x: marginX,
        y: boxBottom,
        width: contentWidth,
        height: boxH,
        color: palette.white,
        borderColor: palette.muted,
        borderWidth: 0.7,
      });

      let cy = drawWrappedLines(page, fixedLines, marginX + 9, ctx.y - 7, fontRegular, 9, 12, palette.muted);
      for (let i = 0; i < lineCount; i += 1) {
        cy -= lineSpacing;
        page.drawLine({
          start: { x: marginX + 9, y: cy },
          end: { x: marginX + contentWidth - 9, y: cy },
          thickness: 0.45,
          color: palette.muted,
        });
      }

      ctx.y = boxBottom - 8;
    },
  },
];
