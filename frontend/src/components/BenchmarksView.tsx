"use client";

import React from "react";
import {
  benchmarkData,
  findBenchmark,
  fmtMs,
  fmtPct,
  type BenchmarkEntry,
} from "@/lib/benchmarkIntervals";
import { TrustReliabilitySection } from "@/components/TrustReliabilitySection";
import { BenignBenchmarksSection } from "@/components/BenignBenchmarksSection";
import { ConformalBenchmarksSection } from "@/components/ConformalBenchmarksSection";
import { CutoffExplorer } from "@/components/CutoffExplorer";

function IntervalBar({ entry }: { entry: BenchmarkEntry }) {
  const isDeg = Boolean(entry.cluster_ci.degenerate);
  const isAuc = entry.metric_type === "auc";
  const lo = Math.max(0, Math.min(100, entry.display.ci_low_pct));
  const hi = Math.max(0, Math.min(100, entry.display.ci_high_pct));
  const pt = Math.max(0, Math.min(100, entry.point * 100));

  const ariaLabel = isDeg && isAuc
    ? `${entry.label}: ${entry.display.point_text}, perfect separation on ${entry.n_units} ${entry.unit_noun}, interval is not reliable.`
    : `${entry.label}: ${entry.display.point_text}, ${entry.display.plain_range}, ${entry.display.size_text}.`;

  return (
    <div className="ci-bar-wrap" role="img" aria-label={ariaLabel}>
      <div className="ci-bar-track">
        {!(isDeg && isAuc) && (
          <div
            className={`ci-bar-whisker ${isDeg ? "is-exact" : "is-bootstrap"}`}
            style={{ left: `${lo}%`, width: `${Math.max(hi - lo, 0.8)}%` }}
          />
        )}
        <div
          className={`ci-bar-dot ${isDeg && isAuc ? "is-warn" : isDeg ? "is-exact" : ""}`}
          style={{ left: `${pt}%` }}
        />
      </div>
      <div className="ci-bar-scale" aria-hidden="true">
        <span>0%</span>
        <span>50%</span>
        <span>100%</span>
      </div>
    </div>
  );
}

function BenchmarkCard({ entry }: { entry: BenchmarkEntry }) {
  const isDeg = Boolean(entry.cluster_ci.degenerate);
  const isAuc = entry.metric_type === "auc";

  return (
    <article className="ci-card" aria-labelledby={`ci-title-${entry.id}`}>
      <div className="ci-card-top">
        <div>
          <span className="ci-card-dataset">{entry.dataset_label}</span>
          <h4 id={`ci-title-${entry.id}`} className="ci-card-title">
            {entry.short_label}
          </h4>
        </div>
        {entry.small_test && (
          <span className="ci-small-badge" title={entry.small_test_reasons.join("; ")}>
            Small test
          </span>
        )}
      </div>

      <div className="ci-card-score-row">
        <span className="ci-card-point">{entry.display.point_text}</span>
        {entry.n_correct_slices !== undefined && (
          <span className="ci-card-frac">
            ({entry.n_correct_slices}/{entry.n_slices} slices)
          </span>
        )}
      </div>

      <IntervalBar entry={entry} />

      <p className="ci-card-range">
        {isDeg && isAuc ? (
          <strong>{entry.display.plain_range}.</strong>
        ) : isDeg ? (
          <>
            Perfect on this test, but only <strong>{entry.n_units} {entry.unit_noun}</strong> were tested,
            so real accuracy could be lower (<strong>{entry.display.plain_range}</strong>).
          </>
        ) : (
          <>
            95% range: <strong>{entry.display.plain_range}</strong>.
          </>
        )}
      </p>

      <p className="ci-card-size">{entry.display.size_text}</p>
      {entry.small_test && (
        <p className="ci-card-small-note">
          Small test: {entry.small_test_reasons.join("; ")}.
        </p>
      )}
    </article>
  );
}

export const BenchmarksView: React.FC = () => {
  const cm = benchmarkData.chest_ct_confusion_matrix;
  const legacy = benchmarkData.legacy_comparison;
  const legIqAcc = legacy.metrics.find((m) => m.id === "legacy_iqoth_binary_acc");
  const legIqSpec = legacy.metrics.find((m) => m.id === "legacy_iqoth_spec");
  const legIqSens = legacy.metrics.find((m) => m.id === "legacy_iqoth_sens");
  const legChBin = legacy.metrics.find((m) => m.id === "legacy_chest_bin");
  const legChSub = legacy.metrics.find((m) => m.id === "legacy_chest_sub");

  const v2IqAcc = findBenchmark("iqoth_binary_acc");
  const v2IqSpec = findBenchmark("iqoth_specificity");
  const v2IqSens = findBenchmark("iqoth_sensitivity");
  const v2ChBin = findBenchmark("chest_binary_acc");
  const v2ChSub = findBenchmark("chest_subtype_acc");
  const v2CombAcc = findBenchmark("combined_binary_acc");
  const v2MacroF1 = findBenchmark("chest_subtype_macro_f1");

  const meta = benchmarkData.metadata;
  const splits = benchmarkData.split_summary;
  const lat = benchmarkData.latency;

  const pctNum = (v: number) => `${v.toFixed(1)}%`;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "20px", width: "100%" }}>
      {/* HOW TO READ THESE NUMBERS */}
      <section className="benchmark-card-box" aria-labelledby="how-to-read-heading">
        <div className="ci-section-head">
          <h3 id="how-to-read-heading">How to read these numbers</h3>
          <span className="ci-pill-dark">Held-out test scans only</span>
        </div>
        <div className="ci-guide-grid">
          <div className="ci-guide-item">
            <strong>What the 95% range means</strong>
            <p>
              Each score shows a likely range, not a guarantee. A wide range means the test was small,
              so the real score could be noticeably higher or lower.
            </p>
          </div>
          <div className="ci-guide-item">
            <strong>Why patients and scan groups matter</strong>
            <p>
              Slices from the same person look very similar. We count whole patients and scan series
              together instead of pretending each slice is a brand-new person.
            </p>
          </div>
          <div className="ci-guide-item">
            <strong>What these ranges do not cover</strong>
            <p>{meta.limitations_note}</p>
          </div>
        </div>
      </section>

      {/* HEADLINE BENCHMARK CARDS */}
      <section className="benchmark-card-box" aria-labelledby="headline-benchmarks-heading">
        <div className="ci-section-head">
          <h3 id="headline-benchmarks-heading">
            V2 Test Results With 95% Ranges
          </h3>
          <span className="ci-pill-dark">
            {splits.combined_binary_slices} binary slices &bull; {splits.combined_binary_units} independent units
          </span>
        </div>
        <p className="ci-section-lead">
          All scores come straight from saved held-out test results loaded from{" "}
          <code>benchmark_intervals_public.json</code>. {splits.exclusions_note}
        </p>

        <div className="ci-cards-grid">
          {benchmarkData.headline_benchmarks.map((entry) => (
            <BenchmarkCard key={entry.id} entry={entry} />
          ))}
        </div>
      </section>

      {/* 4-CLASS CONFUSION MATRIX & PER-CLASS RANGES */}
      <section id="confusion-matrix" className="benchmark-card-box" aria-labelledby="cm-heading">
        <div className="ci-section-head">
          <h3 id="cm-heading">
            Lung Cancer Type Table ({cm.n_slices} Slices, {cm.n_groups} Scan Groups)
          </h3>
          {v2MacroF1 && (
            <span className="ci-pill-dark">
              Macro F1: {v2MacroF1.display.point_text} ({v2MacroF1.display.ci_low_pct.toFixed(1)}&ndash;{v2MacroF1.display.ci_high_pct.toFixed(1)}%)
            </span>
          )}
        </div>
        <p className="ci-section-lead">
          Telling lung cancer subtypes apart from one slice is much harder than spotting cancer vs. healthy lungs.
          Classes with fewer than {meta.small_test_thresholds.min_units_minor_class} scan groups are flagged as small.
        </p>

        <div className="table-scroll-hint">
          <span>Swipe table horizontally</span>
          <span>&rarr;</span>
        </div>

        <div className="table-responsive-scroll table-card-frosted">
          <table className="ci-table">
            <thead>
              <tr>
                <th style={{ textAlign: "left" }}>Actual class (slices / groups)</th>
                {cm.classes.map((c) => (
                  <th key={c}>{c}</th>
                ))}
                <th>Recall (95% range)</th>
                <th>Precision (95% range)</th>
              </tr>
            </thead>
            <tbody>
              {cm.matrix.map((row, rIdx) => {
                const pc = benchmarkData.subtype_per_class[rIdx];
                return (
                  <tr key={pc.short_name}>
                    <td style={{ textAlign: "left", fontWeight: 800 }}>
                      {pc.short_name} ({pc.support_slices} / {pc.support_groups} grp{pc.support_groups === 1 ? "" : "s"})
                      {pc.small_class_flag && <span className="ci-inline-flag">Small</span>}
                    </td>
                    {row.map((val, cIdx) => {
                      const isDiag = rIdx === cIdx;
                      return (
                        <td
                          key={cIdx}
                          className={isDiag ? "ci-cm-diag" : val > 0 ? "ci-cm-err" : "ci-cm-zero"}
                        >
                          {val}
                        </td>
                      );
                    })}
                    <td>
                      <strong>{fmtPct(pc.recall.point, 1)}</strong>{" "}
                      <span className="ci-range-muted">
                        ({pctNum(pc.recall.ci_low_pct_outward)}&ndash;{pctNum(pc.recall.ci_high_pct_outward)})
                      </span>
                    </td>
                    <td>
                      <strong>{fmtPct(pc.precision.point, 1)}</strong>{" "}
                      <span className="ci-range-muted">
                        {pc.precision.degenerate
                          ? `(only ${pc.support_groups} grp${pc.support_groups === 1 ? "" : "s"}; range unreliable)`
                          : `(${pctNum(pc.precision.ci_low_pct_outward)}–${pctNum(pc.precision.ci_high_pct_outward)})`}
                      </span>
                      {pc.precision.zero_pred_resamples > 0 && (
                        <div className="ci-tiny-note">
                          0 predicted in {pc.precision.zero_pred_resamples.toLocaleString()} resamples
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* BEFORE VS AFTER (NOT PAIRED!) */}
      <section className="benchmark-card-box" aria-labelledby="legacy-heading">
        <div className="ci-section-head">
          <h3 id="legacy-heading">Earlier Model vs. Current V2 (Not the Same Scans)</h3>
          <span className="ci-small-badge">Not a paired test</span>
        </div>
        <div className="ci-warning-box" role="note">
          <strong>Important note:</strong> {legacy.plain_note}
        </div>

        <div className="table-scroll-hint">
          <span>Swipe table horizontally</span>
          <span>&rarr;</span>
        </div>

        <div className="table-responsive-scroll table-card-frosted">
          <table className="ci-table">
            <thead>
              <tr>
                <th style={{ textAlign: "left" }}>Check</th>
                <th>Earlier model (approx., grouping unknown)</th>
                <th>Current V2 (cluster-aware 95% range)</th>
              </tr>
            </thead>
            <tbody>
              {[
                { label: "IQ-OTH/NCCD Normal vs. Malignant", oldM: legIqAcc, newM: v2IqAcc },
                { label: "IQ-OTH/NCCD Healthy specificity", oldM: legIqSpec, newM: v2IqSpec },
                { label: "IQ-OTH/NCCD Malignant sensitivity", oldM: legIqSens, newM: v2IqSens },
                { label: "chest_ct Normal vs. Cancer", oldM: legChBin, newM: v2ChBin },
                { label: "chest_ct 4-class subtype", oldM: legChSub, newM: v2ChSub },
              ].map(({ label, oldM, newM }) => (
                <tr key={label}>
                  <td style={{ textAlign: "left", fontWeight: 700 }}>{label}</td>
                  <td>
                    {oldM ? (
                      <>
                        <strong>{fmtPct(oldM.point, 1)}</strong> ({oldM.k}/{oldM.n} images)
                        <div className="ci-tiny-note">
                          approx. {pctNum(oldM.ci_low_pct_outward)}&ndash;{pctNum(oldM.ci_high_pct_outward)}
                        </div>
                      </>
                    ) : "—"}
                  </td>
                  <td>
                    {newM ? (
                      <>
                        <strong>{newM.display.point_text}</strong> ({newM.display.size_text})
                        <div className="ci-tiny-note">{newM.display.plain_range}</div>
                      </>
                    ) : "—"}
                  </td>
                </tr>
              ))}
              {v2CombAcc && (
                <tr>
                  <td style={{ textAlign: "left", fontWeight: 700 }}>Combined cross-hospital binary</td>
                  <td>Not tested on earlier models</td>
                  <td>
                    <strong>{v2CombAcc.display.point_text}</strong> ({v2CombAcc.display.size_text})
                    <div className="ci-tiny-note">{v2CombAcc.display.plain_range}</div>
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* PER-BACKBONE BREAKDOWN */}
      <section className="benchmark-card-box" aria-labelledby="backbone-heading">
        <div className="ci-section-head">
          <h3 id="backbone-heading">Each Helper Model on Its Own</h3>
          <span className="ci-pill-dark">Weights: {Object.values(meta.calibration_config.weights).map((w) => fmtPct(w, 0)).join(" / ")}</span>
        </div>

        <div className="table-scroll-hint">
          <span>Swipe table horizontally</span>
          <span>&rarr;</span>
        </div>

        <div className="table-responsive-scroll table-card-frosted">
          <table className="ci-table">
            <thead>
              <tr>
                <th style={{ textAlign: "left" }}>Model</th>
                <th>Vote share</th>
                <th>IQ-OTH binary</th>
                <th>chest_ct binary</th>
                <th>chest_ct 4-class</th>
                <th>Combined binary</th>
              </tr>
            </thead>
            <tbody>
              {benchmarkData.per_backbone.map((bb) => {
                const m = bb.metrics;
                return (
                  <tr key={bb.tag}>
                    <td style={{ textAlign: "left", fontWeight: 800 }}>
                      {bb.name} <span className="ci-range-muted">({bb.input_px}px)</span>
                    </td>
                    <td>{fmtPct(bb.weight, 0)}</td>
                    <td>
                      <strong>{m.iq_bin_acc.display.point_text}</strong>
                      <div className="ci-tiny-note">{m.iq_bin_acc.display.plain_range}</div>
                    </td>
                    <td>
                      <strong>{m.ch_bin_acc.display.point_text}</strong>
                      <div className="ci-tiny-note">{m.ch_bin_acc.display.plain_range}</div>
                    </td>
                    <td>
                      <strong>{fmtPct(m.ch_sub_acc.point, 2)}</strong>
                      <div className="ci-tiny-note">
                        {fmtPct(m.ch_sub_acc.ci_low, 1)}&ndash;{fmtPct(m.ch_sub_acc.ci_high, 1)}
                      </div>
                    </td>
                    <td>
                      <strong>{m.all_bin_acc.display.point_text}</strong>
                      <div className="ci-tiny-note">{m.all_bin_acc.display.plain_range}</div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* WARM LATENCY */}
      {lat && (
        <section className="benchmark-card-box" aria-labelledby="latency-heading">
          <div className="ci-section-head">
            <h3 id="latency-heading">Speed Check ({lat.n_runs} Warm Runs)</h3>
            <span className="ci-pill-dark">{lat.device_name}</span>
          </div>
          <p className="ci-section-lead">
            Direct model time only (all {lat.tta_views} test views on one sample scan). Full web requests take longer
            because they also include the scan check and network transfer.
          </p>
          <div className="trust-metrics-row">
            <div className="trust-metric-tile">
              <span className="trust-metric-k">Typical time (median)</span>
              <span className="trust-metric-v">{fmtMs(lat.p50_ms)}</span>
              <span className="trust-metric-sub">
                95% range: {fmtMs(lat.p50_ci_low_ms)}&ndash;{fmtMs(lat.p50_ci_high_ms)}
              </span>
            </div>
            <div className="trust-metric-tile">
              <span className="trust-metric-k">Slow end (p95)</span>
              <span className="trust-metric-v">{fmtMs(lat.p95_ms)}</span>
              <span className="trust-metric-sub">
                95% range: {fmtMs(lat.p95_ci_low_ms)}&ndash;{fmtMs(lat.p95_ci_high_ms)}
              </span>
            </div>
            <div className="trust-metric-tile">
              <span className="trust-metric-k">Fastest / Slowest</span>
              <span className="trust-metric-v">{fmtMs(lat.min_ms)}</span>
              <span className="trust-metric-sub">Max: {fmtMs(lat.max_ms)}</span>
            </div>
          </div>
        </section>
      )}

      {/* EXPANDABLE TECHNICAL DETAILS */}
      <section className="benchmark-card-box">
        <details className="ci-tech-details">
          <summary>Technical details (statistical methods, naive comparison, and reproducibility)</summary>
          <div className="ci-tech-body">
            <p>
              <strong>Generated:</strong> <code>{meta.generated_at_utc}</code> &bull; <strong>Commit:</strong>{" "}
              <code>{meta.git_commit}</code> &bull; <strong>Bootstrap resamples:</strong>{" "}
              <code>{meta.n_boot.toLocaleString()}</code> (seed <code>{meta.seed}</code>) &bull;{" "}
              <strong>Calibration:</strong> <code>malig_threshold={meta.calibration_config.malig_threshold}</code>,{" "}
              <code>iq_blend={meta.calibration_config.iq_blend}</code>.
            </p>
            <p>
              <strong>Methods:</strong> Headline ranges use a stratified cluster bootstrap (resampling whole patients
              or scan groups with replacement). Zero-error proportions report exact unit-level Clopper-Pearson bounds
              using mean predicted probability per unit. Outward rounding floors lower bounds and ceils upper bounds.
            </p>

            <h4>Cluster-aware vs. naive slice-level 95% intervals</h4>
            <div className="table-responsive-scroll table-card-frosted">
              <table className="ci-table">
                <thead>
                  <tr>
                    <th style={{ textAlign: "left" }}>Benchmark</th>
                    <th>Cluster-aware 95% CI</th>
                    <th>Naive slice-level 95% CI</th>
                    <th>Width ratio</th>
                    <th>Unit-level exact (Clopper-Pearson)</th>
                  </tr>
                </thead>
                <tbody>
                  {benchmarkData.headline_benchmarks.map((b) => (
                    <tr key={b.id}>
                      <td style={{ textAlign: "left", fontWeight: 700 }}>{b.short_label}</td>
                      <td>
                        {b.cluster_ci.degenerate
                          ? "degenerate"
                          : `${fmtPct(b.cluster_ci.low, 1)}–${fmtPct(b.cluster_ci.high, 1)}`}
                      </td>
                      <td>
                        {fmtPct(b.naive_wilson_ci.low, 1)}&ndash;{fmtPct(b.naive_wilson_ci.high, 1)}
                      </td>
                      <td>{b.width_ratio_cluster_vs_naive !== null ? `${b.width_ratio_cluster_vs_naive}x` : "n/a"}</td>
                      <td>
                        {b.unit_level_exact
                          ? `${b.unit_level_exact.k_units}/${b.unit_level_exact.n_units} (${pctNum(b.unit_level_exact.ci_low_pct_outward)}–${pctNum(b.unit_level_exact.ci_high_pct_outward)})`
                          : "n/a"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <h4>Coverage simulation (Beta-Binomial clustered slices)</h4>
            <div className="table-responsive-scroll table-card-frosted">
              <table className="ci-table">
                <thead>
                  <tr>
                    <th style={{ textAlign: "left" }}>Scenario</th>
                    <th>Clusters</th>
                    <th>ICC</th>
                    <th>Cluster bootstrap coverage</th>
                    <th>Naive Wilson coverage</th>
                    <th>Width ratio</th>
                  </tr>
                </thead>
                <tbody>
                  {benchmarkData.coverage_simulation.scenarios.map((s) => (
                    <tr key={s.scenario}>
                      <td style={{ textAlign: "left" }}>{s.scenario}</td>
                      <td>{s.n_clusters}</td>
                      <td>{s.within_cluster_icc.toFixed(2)}</td>
                      <td>{fmtPct(s.cluster_bootstrap_coverage, 1)} (&plusmn;{fmtPct(s.cluster_bootstrap_mc_se, 1)})</td>
                      <td>{fmtPct(s.naive_wilson_coverage, 1)} (&plusmn;{fmtPct(s.naive_wilson_mc_se, 1)})</td>
                      <td>{s.width_ratio}x</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <p style={{ marginTop: "10px" }}>
              <strong>Weights bundle SHA-256:</strong> <code>{meta.weights_sha256_bundle}</code>
            </p>
            {benchmarkData.reconciliation.has_large_discrepancy && (
              <p>
                <strong>Reconciliation flags (&gt;0.1 pp):</strong>{" "}
                {benchmarkData.reconciliation.entries
                  .filter((e) => e.flagged)
                  .map((e) => `${e.metric}: ${e.published_pct}% published vs ${e.recomputed_pct}% recomputed (${e.diff_pp} pp)`)
                  .join("; ")}
              </p>
            )}
          </div>
        </details>
      </section>

      {/* Trust and Reliability subsection rendered directly from reports/confidence_triage.json */}
      <TrustReliabilitySection />

      {/* Conformal prediction set subsection rendered directly from frontend/src/data/conformal_public.json */}
      <ConformalBenchmarksSection />
      {/* Interactive Cutoff Explorer (no scan marker) driven by roc_data_public.json */}
      <CutoffExplorer mode="benchmarks" />

      {/* Benign class check subsection rendered directly from reports/benign_check.json */}
      <BenignBenchmarksSection />
    </div>
  );
};
