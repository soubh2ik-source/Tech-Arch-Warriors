"use client";

import React, { useEffect, useMemo, useState } from "react";
import { DocumentIcon, CloseIcon, PrintIcon } from "@/components/Icons";
import { REPORT_COPY } from "@/content/reportCopy";
import rocDataRaw from "@/data/roc_data_public.json";
import { exportReportPdfInBrowser } from "@/lib/pdf/browserExport";
import { getReportDisplayModel } from "@/lib/pdf/displayModel";
import {
  MAX_CASE_LABEL_LENGTH,
  createShortReportId,
  formatReportTimestamp,
  sanitizeCaseLabel,
} from "@/lib/pdf/sanitize";
import { SliceProbabilityCurve } from "@/components/SliceProbabilityCurve";
import {
  PredictionResult,
  ActiveScan,
  ClinicianUser,
  ExplainResult,
  BenignCheckPayload,
  SeriesPredictionResponse,
} from "@/types/medical";

interface ReportModalProps {
  isOpen: boolean;
  onClose: () => void;
  result: PredictionResult | null;
  scan: ActiveScan | null;
  /** Retained for caller compatibility; intentionally never printed in formal reports. */
  user: ClinicianUser;
  explainResult?: ExplainResult | null;
  seriesResult?: SeriesPredictionResponse | null;
  benignCheckOverride?: BenignCheckPayload | null;
  customCutoff?: number | null;
}

function DownloadPdfIcon({ size = 16 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
      <polyline points="7 10 12 15 17 10" />
      <line x1="12" y1="15" x2="12" y2="3" />
    </svg>
  );
}

const ReportModalContent: React.FC<Omit<ReportModalProps, "isOpen" | "user">> = ({
  onClose,
  result,
  scan,
  explainResult,
  seriesResult,
  benignCheckOverride,
  customCutoff = null,
}) => {
  const [includeHeatmap, setIncludeHeatmap] = useState(true);
  const [includeReviewerNotes, setIncludeReviewerNotes] = useState(true);
  const [caseLabel, setCaseLabel] = useState("");
  const [modelVersion, setModelVersion] = useState<string>(
    REPORT_COPY.toolDetails.modelVersionFallback
  );
  const [exportState, setExportState] = useState<
    "idle" | "working" | "success" | "opened_tab" | "error"
  >("idle");
  const [exportError, setExportError] = useState<string | null>(null);
  const [naturalScanSize, setNaturalScanSize] = useState<{
    width: number;
    height: number;
  } | null>(null);

  // Generated once per modal open so UI preview, Print preview, and Downloaded PDF match identically.
  const [sessionStamp] = useState(() => {
    const now = new Date();
    return {
      date: now,
      reportId: createShortReportId(now),
      displayTime: formatReportTimestamp(now),
    };
  });

  useEffect(() => {
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => controller.abort(), 2500);
    fetch("/api/health", { signal: controller.signal })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data && typeof data.version === "string" && data.version.trim()) {
          setModelVersion(data.version.trim());
        }
      })
      .catch(() => {
        // Keep fallback version text when offline.
      })
      .finally(() => {
        window.clearTimeout(timeoutId);
      });
    return () => {
      window.clearTimeout(timeoutId);
      controller.abort();
    };
  }, []);

  const cutoffRatesLine = useMemo(() => {
    if (customCutoff === null || customCutoff === undefined || Math.abs(customCutoff - 0.5) <= 1e-6) {
      return null;
    }
    const comb = (rocDataRaw as { views: { combined: { sizes: { total_slices: number; total_units: number }; cutoffs: Array<{ cutoff: number; sensitivity: { point: number }; specificity: { point: number } }> } } }).views.combined;
    const hit = comb.cutoffs.find((c) => Math.abs(c.cutoff - customCutoff) < 1e-6);
    if (!hit) return null;
    const caught = Math.round(hit.sensitivity.point * 100);
    const flagged = Math.round((1 - hit.specificity.point) * 100);
    return `About ${caught} of 100 cancer scans caught; about ${flagged} of 100 healthy scans wrongly flagged (${comb.sizes.total_slices} test scans, ${comb.sizes.total_units} patients/groups).`;
  }, [customCutoff]);

  const display = useMemo(() => {
    if (!result) return null;
    return getReportDisplayModel({
      result,
      explainResult,
      benignCheckOverride,
      includeHeatmap: Boolean(includeHeatmap && explainResult),
      scanCheckPassed: true,
      customCutoff,
      cutoffRatesLine,
    });
  }, [result, explainResult, benignCheckOverride, includeHeatmap, customCutoff, cutoffRatesLine]);

  const cleanCaseLabel = sanitizeCaseLabel(caseLabel);
  const showHeatmapSection = Boolean(display?.heatmap);
  const showBenignSection = Boolean(display?.benign);
  const showConfidenceSection = Boolean(display?.confidence);
  const showPossibleResultsSection = Boolean(display?.predictionSet);
  const showCutoffSection = Boolean(display?.cutoffInfo);

  // Compute exact sequential section numbers matching buildReportPdf.ts.
  const sectionNumbers = useMemo(() => {
    let n = 0;
    const next = () => {
      n += 1;
      return n;
    };
    return {
      scanDetails: next(),
      resultSummary: next(),
      modelScores: next(),
      confidence: showConfidenceSection ? next() : null,
      possibleResults: showPossibleResultsSection ? next() : null,
      cutoffView: showCutoffSection ? next() : null,
      heatmap: showHeatmapSection ? next() : null,
      benign: showBenignSection ? next() : null,
      importantInfo: next(),
      toolDetails: next(),
      reviewerNotes: includeReviewerNotes ? next() : null,
    };
  }, [
    showConfidenceSection,
    showPossibleResultsSection,
    showCutoffSection,
    showHeatmapSection,
    showBenignSection,
    includeReviewerNotes,
  ]);

  const imageSizeText = naturalScanSize
    ? `${naturalScanSize.width} x ${naturalScanSize.height} pixels${
        Math.max(naturalScanSize.width, naturalScanSize.height) > 1200
          ? REPORT_COPY.scanDetails.resizedSuffix
          : ""
      }`
    : result?.metadata?.original_dimensions
      ? `${result.metadata.original_dimensions.replace(/x/i, " x ")} pixels`
      : REPORT_COPY.scanDetails.imageSizeUnknown;

  const isRefer = display?.confidence?.triageState === "refer_to_radiologist";
  const isReview = display?.confidence?.triageState === "review_recommended";
  const isConfident = display?.confidence?.triageState === "confident";

  const statusLabel = display?.confidence
    ? (
        REPORT_COPY.triageBanners[display.confidence.triageState] ??
        REPORT_COPY.triageBanners.unavailable
      ).label
    : null;

  const foundLabel = isRefer
    ? REPORT_COPY.summary.leadingLabel
    : REPORT_COPY.summary.foundLabel;
  const foundNote = display?.isMalignant
    ? REPORT_COPY.summary.malignantFindingNote
    : REPORT_COPY.summary.normalFindingNote;
  const sureValue =
    display?.confidence &&
    display.confidence.triageState !== "unavailable" &&
    display.confidence.detectionLevelLabel &&
    display.confidence.detectionPercentText
      ? `${display.confidence.detectionLevelLabel} (${display.confidence.detectionPercentText} adjusted detection score)`
      : display?.confidence && display.confidence.triageState === "unavailable"
        ? `${REPORT_COPY.summary.confidenceUnavailableValue} (${display.topScorePercentText} ${REPORT_COPY.summary.modelScoreSuffix})`
        : display
          ? `${display.topScorePercentText} ${REPORT_COPY.summary.modelScoreSuffix}`
          : "";
  const nextStep = isRefer
    ? REPORT_COPY.summary.nextStepRefer
    : isReview
      ? REPORT_COPY.summary.nextStepReview
      : isConfident
        ? REPORT_COPY.summary.nextStepConfident
        : REPORT_COPY.summary.nextStepFallback;

  const handlePrint = () => {
    window.print();
  };

  const handleCaseLabelChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const noControls = e.target.value.replace(/[\u0000-\u001F\u007F-\u009F]/g, "");
    setCaseLabel(noControls.slice(0, MAX_CASE_LABEL_LENGTH));
  };

  const handleDownloadPdf = async () => {
    if (!result || exportState === "working") return;
    setExportState("working");
    setExportError(null);
    try {
      const outcome = await exportReportPdfInBrowser({
        result,
        scan,
        explainResult,
        benignCheckOverride,
        includeHeatmap: Boolean(includeHeatmap && explainResult),
        includeReviewerNotes,
        caseLabel: cleanCaseLabel,
        modelVersion,
        scanCheckPassed: true,
        reportId: sessionStamp.reportId,
        generatedAt: sessionStamp.date,
        customCutoff,
        cutoffRatesLine,
      });
      setExportState(outcome.mode === "opened_tab" ? "opened_tab" : "success");
    } catch {
      setExportState("error");
      setExportError(REPORT_COPY.controls.downloadError);
    }
  };

  const handleScanLoad = (e: React.SyntheticEvent<HTMLImageElement>) => {
    const img = e.currentTarget;
    if (img.naturalWidth && img.naturalHeight) {
      setNaturalScanSize({ width: img.naturalWidth, height: img.naturalHeight });
    }
  };

  const bannerConfig = isRefer
    ? REPORT_COPY.triageBanners.refer_to_radiologist
    : isReview
      ? REPORT_COPY.triageBanners.review_recommended
      : null;

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div
        className="modal-dialog formal-report-modal-dialog"
        style={{ maxWidth: 820 }}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="Automated Lung CT Analysis Report"
      >
        <div className="modal-header">
          <span className="modal-title">
            <DocumentIcon size={18} />
            <span>Automated Lung CT Analysis Report</span>
          </span>
          <button className="tool-btn" onClick={onClose} aria-label="Close report">
            <CloseIcon size={16} />
          </button>
        </div>

        <div className="modal-body formal-report-modal-body" id="printable-report">
          <article className="formal-paper" aria-label="Report preview matching downloaded PDF">
            {/* Letterhead (matches PDF letterhead on every page) */}
            <header className="formal-letterhead">
              <div className="formal-brand">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src="/logo.png"
                  alt="PulmoAI logo"
                  className="formal-logo"
                />
                <div>
                  <div className="formal-brand-name">{REPORT_COPY.brandName}</div>
                  <div className="formal-brand-sub">{REPORT_COPY.letterheadSubtitle}</div>
                </div>
              </div>

              <table className="formal-meta-table">
                <tbody>
                  <tr>
                    <th>{REPORT_COPY.reportNoLabel}</th>
                    <td className="is-strong">{sessionStamp.reportId}</td>
                  </tr>
                  <tr>
                    <th>{REPORT_COPY.generatedLabel}</th>
                    <td>{sessionStamp.displayTime}</td>
                  </tr>
                  <tr>
                    <th>{REPORT_COPY.reportTypeLabel}</th>
                    <td>{REPORT_COPY.reportTypeValue}</td>
                  </tr>
                  <tr>
                    <th>{REPORT_COPY.toolVersionLabel}</th>
                    <td>{modelVersion}</td>
                  </tr>
                </tbody>
              </table>
            </header>

            {result && display ? (
              <>
                {/* Prominent top-of-page-1 banner for review / refer */}
                {bannerConfig && (
                  <div
                    className={`formal-alert-banner ${isRefer ? "is-refer" : "is-review"}`}
                    role="alert"
                  >
                    <div className="formal-alert-title">{bannerConfig.title}</div>
                    <p className="formal-alert-body">{bannerConfig.body}</p>
                    {isRefer &&
                      display.confidence &&
                      display.confidence.overallTop3.length > 0 && (
                        <p className="formal-alert-top3">
                          Top 3 model scores:{" "}
                          {display.confidence.overallTop3
                            .map((item, idx) => `${idx + 1}. ${item.className} (${item.percentText})`)
                            .join("   |   ")}
                        </p>
                      )}
                  </div>
                )}

                {/* Title block */}
                <div className="formal-title-block">
                  <h1 className="formal-title">{REPORT_COPY.reportTitle}</h1>
                  <p className="formal-subtitle">{REPORT_COPY.reportSubtitle}</p>
                </div>

                {/* Section 1: Scan details (never displays original file name) */}
                <section className="formal-section">
                  <h2 className="formal-section-heading">
                    {sectionNumbers.scanDetails}. {REPORT_COPY.sectionTitles.scanDetails}
                  </h2>
                  <table className="formal-kv-table">
                    <tbody>
                      {cleanCaseLabel && (
                        <tr>
                          <th>{REPORT_COPY.scanDetails.caseLabelRow}</th>
                          <td>{cleanCaseLabel}</td>
                        </tr>
                      )}
                      <tr>
                        <th>{REPORT_COPY.scanDetails.imageTypeRow}</th>
                        <td>{REPORT_COPY.scanDetails.imageTypeValue}</td>
                      </tr>
                      <tr>
                        <th>{REPORT_COPY.scanDetails.imageSizeRow}</th>
                        <td>{imageSizeText}</td>
                      </tr>
                      <tr>
                        <th>{REPORT_COPY.scanDetails.scanCheckRow}</th>
                        <td>{REPORT_COPY.scanDetails.scanCheckPassed}</td>
                      </tr>
                    </tbody>
                  </table>

                  {!showHeatmapSection && (
                    <figure className="formal-single-figure">
                      <div className="formal-image-frame">
                        {scan?.dataUrl ? (
                          /* eslint-disable-next-line @next/next/no-img-element */
                          <img
                            src={scan.dataUrl}
                            alt="Uploaded axial chest CT image"
                            onLoad={handleScanLoad}
                          />
                        ) : (
                          <span className="formal-image-fallback">
                            {REPORT_COPY.scan.scanMissingFallback}
                          </span>
                        )}
                      </div>
                      <figcaption className="formal-fig-caption">
                        {REPORT_COPY.scan.figure1Caption}
                        {naturalScanSize &&
                        Math.max(naturalScanSize.width, naturalScanSize.height) > 1200
                          ? ` ${REPORT_COPY.scan.figure1ResizedNote}`
                          : ""}
                      </figcaption>
                    </figure>
                  )}
                </section>

                {/* Section 2: Result summary */}
                <section className="formal-section">
                  <h2 className="formal-section-heading">
                    {sectionNumbers.resultSummary}. {REPORT_COPY.sectionTitles.resultSummary}
                  </h2>
                  <div
                    className={`formal-summary-box ${
                      isRefer || isReview ? "is-thick" : ""
                    }`}
                  >
                    {statusLabel && (
                      <div className="formal-summary-status">Status: {statusLabel}</div>
                    )}
                    <div className="formal-summary-grid">
                      <div className="formal-summary-label">{foundLabel}</div>
                      <div>
                        <div className={isRefer ? "formal-summary-val-normal" : "formal-summary-val-bold"}>
                          {display.prediction} ({display.topScorePercentText} model score)
                        </div>
                        <div className="formal-summary-note">{foundNote}</div>
                      </div>

                      <div className="formal-summary-label">{REPORT_COPY.summary.sureLabel}</div>
                      <div className="formal-summary-val-strong">{sureValue}</div>

                      <div className="formal-summary-label">{REPORT_COPY.summary.nextStepLabel}</div>
                      <div className="formal-summary-val-plain">{nextStep}</div>
                    </div>
                  </div>
                </section>

                {/* Section 3: Model scores */}
                <section className="formal-section">
                  <h2 className="formal-section-heading">
                    {sectionNumbers.modelScores}. {REPORT_COPY.sectionTitles.modelScores}
                  </h2>
                  <p className="formal-muted-lead">{REPORT_COPY.scores.subtitle}</p>
                  <table className="formal-scores-table">
                    <thead>
                      <tr>
                        <th className="col-group">{REPORT_COPY.scores.columnClass}</th>
                        <th className="col-score">{REPORT_COPY.scores.columnScore}</th>
                        <th className="col-bar">{REPORT_COPY.scores.columnBar}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {display.probabilities.map((row) => (
                        <tr key={row.className}>
                          <td className={row.isTop ? "is-bold" : ""}>
                            {row.label}
                            {row.isTop ? ` ${REPORT_COPY.scores.leadingMarker}` : ""}
                          </td>
                          <td className={row.isTop ? "is-bold" : ""}>
                            {row.scorePercentText}
                          </td>
                          <td>
                            <div className="formal-bar-track">
                              <div
                                className="formal-bar-fill"
                                style={{
                                  width: `${Math.max(
                                    row.probability > 0 ? 1 : 0,
                                    Math.min(100, row.probability * 100)
                                  )}%`,
                                }}
                              />
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>

                {/* Section 4: Confidence and reliability (optional) */}
                {showConfidenceSection && display.confidence && sectionNumbers.confidence && (
                  <section className="formal-section">
                    <h2 className="formal-section-heading">
                      {sectionNumbers.confidence}. {REPORT_COPY.sectionTitles.confidence}
                    </h2>
                    {display.confidence.triageState === "unavailable" ||
                    !display.confidence.detectionPercentText ? (
                      <div className="formal-plain-box">
                        {REPORT_COPY.confidence.unavailableNote}
                      </div>
                    ) : (
                      <>
                        <table className="formal-kv-table">
                          <tbody>
                            <tr>
                              <th>{REPORT_COPY.confidence.detectionLabel}</th>
                              <td>
                                {display.confidence.detectionLevelLabel} (
                                {display.confidence.detectionPercentText} adjusted score for{" "}
                                {display.confidence.detectionLabel || "leading group"})
                              </td>
                            </tr>
                            <tr>
                              <th>{REPORT_COPY.confidence.subtypeLabel}</th>
                              <td>
                                {display.confidence.subtypeApplicable
                                  ? `${display.confidence.subtypeLevelLabel || "Low"}${
                                      display.confidence.subtypeTop1PercentText
                                        ? ` (${display.confidence.subtypeTop1PercentText} top share among cancer types)`
                                        : ""
                                    }`
                                  : REPORT_COPY.confidence.subtypeNotApplicable}
                              </td>
                            </tr>
                            {display.confidence.membersAgree !== null &&
                              display.confidence.membersTotal !== null && (
                                <tr>
                                  <th>{REPORT_COPY.confidence.agreementLabel}</th>
                                  <td>
                                    {REPORT_COPY.confidence.modelsAgreeTemplate(
                                      display.confidence.membersAgree,
                                      display.confidence.membersTotal
                                    )}
                                  </td>
                                </tr>
                              )}
                            {display.confidence.ttaViewsAgree !== null &&
                              display.confidence.ttaViewsTotal !== null && (
                                <tr>
                                  <th>{REPORT_COPY.confidence.viewsLabel}</th>
                                  <td>
                                    {REPORT_COPY.confidence.viewsAgreeTemplate(
                                      display.confidence.ttaViewsAgree,
                                      display.confidence.ttaViewsTotal
                                    )}
                                  </td>
                                </tr>
                              )}
                            {display.confidence.gatekeeperCosineText !== null && (
                              <tr>
                                <th>{REPORT_COPY.confidence.scanMatchLabel}</th>
                                <td>
                                  {display.confidence.gatekeeperCosineText} (similarity score)
                                </td>
                              </tr>
                            )}
                          </tbody>
                        </table>

                        <div className="formal-sub-heading">
                          {REPORT_COPY.confidence.reasonsHeading}
                        </div>
                        {display.confidence.reasons.length > 0 ? (
                          <ul className="formal-list">
                            {display.confidence.reasons.map((r) => (
                              <li key={r.code}>{r.text}</li>
                            ))}
                          </ul>
                        ) : (
                          <p className="formal-body-p">
                            {REPORT_COPY.confidence.noReasonsText}
                          </p>
                        )}
                      </>
                    )}
                  </section>
                )}

                {/* Section: Possible results list (optional conformal prediction set) */}
                {showPossibleResultsSection && display.predictionSet && sectionNumbers.possibleResults && (
                  <section className="formal-section">
                    <h2 className="formal-section-heading">
                      {sectionNumbers.possibleResults}. {REPORT_COPY.sectionTitles.possibleResults}
                    </h2>
                    <div
                      className={`formal-summary-box ${
                        display.predictionSet.summaryCode === "DETECTION_UNSURE" ? "is-thick" : ""
                      }`}
                    >
                      <div className="formal-summary-status">
                        {display.predictionSet.summaryCode === "DETECTION_UNSURE"
                          ? REPORT_COPY.possibleResults.statusDetUnsure
                          : display.predictionSet.summaryCode === "CANCER_TYPE_UNSURE"
                            ? REPORT_COPY.possibleResults.statusTypeUnsure
                            : REPORT_COPY.possibleResults.statusSingle}
                        {": "}
                        {display.predictionSet.summaryCode === "DETECTION_UNSURE"
                          ? REPORT_COPY.possibleResults.headingDetUnsure
                          : display.predictionSet.summaryCode === "CANCER_TYPE_UNSURE"
                            ? REPORT_COPY.possibleResults.headingTypeUnsure
                            : REPORT_COPY.possibleResults.headingSingle}
                      </div>
                      <p className="formal-summary-val-bold" style={{ margin: "4px 0" }}>
                        {display.predictionSet.classes.join("  |  ")}
                      </p>
                      {display.predictionSet.measuredPctText !== null && (
                        <p className="formal-body-p" style={{ margin: "2px 0" }}>
                          {REPORT_COPY.possibleResults.measuredTemplate(
                            display.predictionSet.measuredPctText,
                            display.predictionSet.goalPctText
                          )}
                        </p>
                      )}
                      {display.predictionSet.belowTargetBeyondError && display.predictionSet.rangeText && (
                        <p className="formal-body-p" style={{ margin: "2px 0", fontWeight: 700 }}>
                          This fell short of the {display.predictionSet.goalPctText}% goal on unseen test scans ({display.predictionSet.rangeText}).
                        </p>
                      )}
                      {display.predictionSet.belowTargetClassesBeyondError.length > 0 && (
                        <p className="formal-body-p" style={{ margin: "2px 0", fontWeight: 700 }}>
                          Below the {display.predictionSet.goalPctText}% goal on unseen test scans: {display.predictionSet.belowTargetClassesBeyondError.join(", ")}.
                        </p>
                      )}
                      {display.predictionSet.smallSampleFlag && (
                        <p className="formal-fig-note" style={{ margin: "2px 0" }}>
                          {REPORT_COPY.possibleResults.smallSampleNote}
                        </p>
                      )}
                      <p className="formal-fig-note" style={{ margin: "2px 0 0 0" }}>
                        {REPORT_COPY.possibleResults.caveat}
                      </p>
                    </div>
                  </section>
                )}

                {/* Section: Cutoff setting used (only when custom cutoff != 0.50) */}
                {showCutoffSection && display.cutoffInfo && sectionNumbers.cutoffView && (
                  <section className="formal-section">
                    <h2 className="formal-section-heading">
                      {sectionNumbers.cutoffView}. {REPORT_COPY.sectionTitles.cutoffView}
                    </h2>
                    <table className="formal-kv-table">
                      <tbody>
                        <tr>
                          <th>{REPORT_COPY.cutoffView.cutoffRow}</th>
                          <td>{display.cutoffInfo.cutoffUsed.toFixed(2)} (preview only; default is 0.50)</td>
                        </tr>
                        <tr>
                          <th>{REPORT_COPY.cutoffView.standardCutoffRow}</th>
                          <td>{display.cutoffInfo.standardResult}</td>
                        </tr>
                        <tr>
                          <th>{REPORT_COPY.cutoffView.customResultRow}</th>
                          <td>{display.cutoffInfo.customResult}</td>
                        </tr>
                        {display.cutoffInfo.ratesLine && (
                          <tr>
                            <th>{REPORT_COPY.cutoffView.ratesRow}</th>
                            <td>{display.cutoffInfo.ratesLine}</td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                    <p
                      className="formal-body-p"
                      style={{
                        marginTop: 6,
                        fontWeight: display.cutoffInfo.flippedToNormal ? 700 : 400,
                      }}
                    >
                      {display.cutoffInfo.flippedToNormal
                        ? REPORT_COPY.cutoffView.flipCaution
                        : REPORT_COPY.cutoffView.customNote}
                    </p>
                  </section>
                )}

                {/* Section 5: Model attention heatmap (optional) */}
                {showHeatmapSection && display.heatmap && sectionNumbers.heatmap && (
                  <section className="formal-section">
                    <h2 className="formal-section-heading">
                      {sectionNumbers.heatmap}. {REPORT_COPY.sectionTitles.heatmap}
                    </h2>
                    <div className="formal-fig-pair">
                      <figure className="formal-fig-cell">
                        <div className="formal-image-frame">
                          {scan?.dataUrl ? (
                            /* eslint-disable-next-line @next/next/no-img-element */
                            <img
                              src={scan.dataUrl}
                              alt="Uploaded axial chest CT image"
                              onLoad={handleScanLoad}
                            />
                          ) : (
                            <span className="formal-image-fallback">
                              {REPORT_COPY.scan.scanMissingFallback}
                            </span>
                          )}
                        </div>
                        <figcaption className="formal-fig-caption">
                          {REPORT_COPY.scan.figure1Caption}
                        </figcaption>
                      </figure>
                      <figure className="formal-fig-cell">
                        <div className="formal-image-frame">
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img
                            src={display.heatmap.overlayDataUrl}
                            alt="Model attention heatmap overlay"
                          />
                        </div>
                        <figcaption className="formal-fig-caption">
                          {REPORT_COPY.scan.figure2Caption}
                        </figcaption>
                      </figure>
                    </div>
                    <p className="formal-fig-note-bold">{REPORT_COPY.scan.heatmapNote}</p>
                    <p className="formal-fig-note">
                      {REPORT_COPY.scan.heatmapAttributionPrefix}{" "}
                      {REPORT_COPY.scan.heatmapAttributionBody} Method:{" "}
                      {display.heatmap.methodLabel}. {REPORT_COPY.scan.heatmapTargetLabel}:{" "}
                      {display.heatmap.targetClass} ({display.heatmap.targetProbabilityText})
                      {display.heatmap.lungFocusQuality === "ok" &&
                      display.heatmap.lungFocusPercentText
                        ? ` | ${REPORT_COPY.scan.heatmapLungFocusLabel}: ${display.heatmap.lungFocusPercentText} (lung area baseline ${display.heatmap.lungAreaBaselineText})`
                        : ""}
                      .
                    </p>
                    {naturalScanSize &&
                      Math.max(naturalScanSize.width, naturalScanSize.height) > 1200 && (
                        <p className="formal-fig-note">{REPORT_COPY.scan.figure1ResizedNote}</p>
                      )}
                  </section>
                )}

                {/* Section 6: Benign nodule check, experimental (optional) */}
                {showBenignSection && display.benign && sectionNumbers.benign && (
                  <section className="formal-section">
                    <h2 className="formal-section-heading">
                      {sectionNumbers.benign}. {REPORT_COPY.sectionTitles.benign}
                    </h2>
                    <div className="formal-benign-box">
                      {display.benign.demo && (
                        <div className="formal-demo-ribbon">{REPORT_COPY.benign.demoRibbon}</div>
                      )}
                      <div className="formal-benign-inner">
                        <p className="formal-benign-status">
                          {REPORT_COPY.benign.statusLabel}:{" "}
                          {display.benign.flagged
                            ? REPORT_COPY.benign.flaggedText
                            : REPORT_COPY.benign.notFlaggedText}{" "}
                          | {REPORT_COPY.benign.agreementLabel}:{" "}
                          {display.benign.agreementWithMain === "conflict"
                            ? REPORT_COPY.benign.agreementConflict
                            : display.benign.agreementWithMain === "consistent"
                              ? REPORT_COPY.benign.agreementConsistent
                              : REPORT_COPY.benign.agreementNotApplicable}
                        </p>

                        {display.benign.agreementWithMain === "conflict" && (
                          <div className="formal-conflict-box">
                            {REPORT_COPY.benign.conflictWarning}
                          </div>
                        )}

                        <div className="formal-muted-label">
                          {REPORT_COPY.benign.scoresHeading}
                        </div>
                        <table className="formal-scores-table formal-scores-compact">
                          <thead>
                            <tr>
                              <th className="col-group-sm">{REPORT_COPY.benign.columnLabel}</th>
                              <th className="col-score-sm">{REPORT_COPY.benign.columnScore}</th>
                              <th className="col-bar">{REPORT_COPY.benign.columnBar}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {[
                              {
                                label: "Normal score",
                                text: display.benign.normalPercentText,
                                pct: parseFloat(display.benign.normalPercentText),
                                bold: false,
                              },
                              {
                                label: "Benign score",
                                text: display.benign.benignPercentText,
                                pct: parseFloat(display.benign.benignPercentText),
                                bold: display.benign.flagged,
                              },
                              {
                                label: "Malignant score",
                                text: display.benign.malignantPercentText,
                                pct: parseFloat(display.benign.malignantPercentText),
                                bold: false,
                              },
                            ].map((r) => (
                              <tr key={r.label}>
                                <td className={r.bold ? "is-bold" : ""}>{r.label}</td>
                                <td className="is-bold">{r.text}</td>
                                <td>
                                  <div className="formal-bar-track">
                                    <div
                                      className="formal-bar-fill"
                                      style={{
                                        width: `${Math.max(
                                          r.pct > 0 ? 1 : 0,
                                          Math.min(100, r.pct)
                                        )}%`,
                                      }}
                                    />
                                  </div>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>

                        <p className="formal-benign-evidence">
                          Tested on {display.benign.benignPatientsValidated} benign patients (
                          {display.benign.benignSlicesValidated} slices) from{" "}
                          {display.benign.hospitalCount === 1
                            ? "one hospital"
                            : `${display.benign.hospitalCount} hospitals`}{" "}
                          ({display.benign.source}).
                        </p>
                        <p className="formal-benign-caution">{REPORT_COPY.benign.caution}</p>
                      </div>
                    </div>
                  </section>
                )}

                {/* Section 7: Important information */}
                <section className="formal-section">
                  <h2 className="formal-section-heading">
                    {sectionNumbers.importantInfo}. {REPORT_COPY.sectionTitles.importantInfo}
                  </h2>
                  <div className="formal-sub-heading-dark">
                    {REPORT_COPY.importantInfo.howToReadHeading}
                  </div>
                  <ul className="formal-list">
                    {REPORT_COPY.importantInfo.howToReadFull.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                  <div className="formal-sub-heading-dark">
                    {REPORT_COPY.importantInfo.cannotTellHeading}
                  </div>
                  <ul className="formal-list">
                    {REPORT_COPY.importantInfo.cannotTellFull.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </section>

                {/* Section 8: Tool details */}
                <section className="formal-section">
                  <h2 className="formal-section-heading">
                    {sectionNumbers.toolDetails}. {REPORT_COPY.sectionTitles.toolDetails}
                  </h2>
                  <div className="formal-tool-box">
                    <p className="formal-body-p">{REPORT_COPY.toolDetails.bodyFull}</p>
                    <p className="formal-tool-meta">
                      {REPORT_COPY.toolDetails.modelVersionLabel}: {modelVersion} |{" "}
                      {REPORT_COPY.toolDetails.reportTypeLabel}: {REPORT_COPY.reportTypeValue} |{" "}
                      {REPORT_COPY.toolDetails.reportDateLabel}: {sessionStamp.displayTime}
                    </p>
                  </div>
                </section>

                {/* Optional multi-slice series summary (when uploaded as DICOM / multi-slice series) */}
                {seriesResult && (
                  <section className="formal-section">
                    <h2 className="formal-section-heading">
                      Multi-Slice Series Summary ({seriesResult.series_id})
                    </h2>
                    <div className="formal-tool-box">
                      <p className="formal-body-p">
                        <strong>Overall series result:</strong> {seriesResult.patient_result.predicted_class} &bull;{" "}
                        <strong>Malignancy score:</strong> {(seriesResult.patient_result.malignancy_score * 100).toFixed(1)}% &bull;{" "}
                        <strong>Rule:</strong> 3-slice rolling average peak
                      </p>
                      <p className="formal-tool-meta" style={{ marginBottom: 8 }}>
                        {seriesResult.patient_result.valid_slice_count} valid / {seriesResult.patient_result.rejected_slice_count} skipped / {seriesResult.patient_result.total_slice_count} total slices |{" "}
                        Window: {seriesResult.window_preset} | Personal details removed in memory ({seriesResult.total_stripped_tags} tags)
                      </p>
                      <SliceProbabilityCurve
                        slices={seriesResult.slices}
                        activeIndex={Math.max(
                          0,
                          seriesResult.slices.findIndex(
                            (s) => s.slice_index === seriesResult.patient_result.peak_slice_index
                          )
                        )}
                        onSelectIndex={() => {}}
                        peakSliceIndex={seriesResult.patient_result.peak_slice_index}
                        maligThreshold={seriesResult.patient_result.malig_threshold}
                        compact
                      />
                    </div>
                  </section>
                )}

                {/* Section 9: Reviewer notes (blank) — toggleable, on by default */}
                {includeReviewerNotes && sectionNumbers.reviewerNotes && (
                  <section className="formal-section">
                    <h2 className="formal-section-heading">
                      {sectionNumbers.reviewerNotes}. {REPORT_COPY.sectionTitles.reviewerNotes}
                    </h2>
                    <div className="formal-reviewer-box">
                      <p className="formal-reviewer-note">{REPORT_COPY.reviewerNotes.fixedText}</p>
                      {Array.from({ length: REPORT_COPY.reviewerNotes.lineCount }).map((_, idx) => (
                        <div key={idx} className="formal-reviewer-line" />
                      ))}
                    </div>
                  </section>
                )}
              </>
            ) : (
              <p className="formal-empty-text">No scan result yet. Check a scan first.</p>
            )}

            {/* Fixed footer (always shown, cannot be disabled) */}
            <footer className="formal-footer">
              <p className="formal-footer-disclaimer">{REPORT_COPY.footerDisclaimer}</p>
              <p className="formal-footer-meta">
                {REPORT_COPY.reportNoLabel} {sessionStamp.reportId}
              </p>
            </footer>
          </article>
        </div>

        <div className="modal-footer report-modal-footer">
          {result && (
            <div className="report-pdf-options">
              <div className="report-pdf-input-group">
                <label htmlFor="report-case-label-input" className="report-pdf-label">
                  {REPORT_COPY.controls.caseLabelTitle}
                </label>
                <input
                  id="report-case-label-input"
                  type="text"
                  className="report-pdf-input"
                  value={caseLabel}
                  onChange={handleCaseLabelChange}
                  maxLength={MAX_CASE_LABEL_LENGTH}
                  placeholder={REPORT_COPY.controls.caseLabelPlaceholder}
                  autoComplete="off"
                  spellCheck={false}
                  aria-describedby="report-case-label-warning"
                />
                <span id="report-case-label-warning" className="report-pdf-warning">
                  {REPORT_COPY.controls.caseLabelWarning}
                </span>
              </div>

              <div className="report-pdf-checkboxes">
                {explainResult && (
                  <label className="report-pdf-checkbox">
                    <input
                      type="checkbox"
                      checked={includeHeatmap}
                      onChange={(e) => setIncludeHeatmap(e.target.checked)}
                      aria-label={REPORT_COPY.controls.includeHeatmapLabel}
                    />
                    <span>{REPORT_COPY.controls.includeHeatmapLabel}</span>
                  </label>
                )}
                <label className="report-pdf-checkbox">
                  <input
                    type="checkbox"
                    checked={includeReviewerNotes}
                    onChange={(e) => setIncludeReviewerNotes(e.target.checked)}
                    aria-label={REPORT_COPY.controls.includeReviewerNotesLabel}
                  />
                  <span>{REPORT_COPY.controls.includeReviewerNotesLabel}</span>
                </label>
              </div>
            </div>
          )}

          <div className="report-pdf-actions-row">
            <div className="report-pdf-status-wrap">
              <p className="report-pdf-privacy">{REPORT_COPY.controls.privacyNote}</p>
              {exportState === "success" && (
                <p className="report-pdf-status is-success" role="status">
                  {REPORT_COPY.controls.downloadSuccess}
                </p>
              )}
              {exportState === "opened_tab" && (
                <p className="report-pdf-status is-success" role="status">
                  {REPORT_COPY.controls.downloadOpenedTab}
                </p>
              )}
              {exportState === "error" && exportError && (
                <p className="report-pdf-status is-error" role="alert">
                  {exportError}
                </p>
              )}
            </div>

            <div className="report-pdf-buttons">
              <button type="button" className="btn-secondary" onClick={onClose}>
                Close
              </button>
              <button
                type="button"
                className="btn-secondary"
                onClick={handlePrint}
                aria-label="Print report"
              >
                <PrintIcon size={16} />
                <span>Print</span>
              </button>
              <button
                type="button"
                className="btn-primary"
                onClick={handleDownloadPdf}
                disabled={!result || exportState === "working"}
                aria-busy={exportState === "working"}
                aria-label={REPORT_COPY.controls.downloadButton}
              >
                <DownloadPdfIcon size={16} />
                <span>
                  {exportState === "working"
                    ? REPORT_COPY.controls.downloadingButton
                    : REPORT_COPY.controls.downloadButton}
                </span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export const ReportModal: React.FC<ReportModalProps> = ({ isOpen, user, ...rest }) => {
  void user;
  if (!isOpen) return null;
  return <ReportModalContent {...rest} />;
};
