/**
 * Single source of truth for plain-language glossary terms shown in tooltips
 * and mirrored in docs/plain-language-glossary.md.
 */

export interface GlossaryEntry {
  key: string;
  term: string;
  plain: string;
  where: string;
}

export const GLOSSARY: Record<string, GlossaryEntry> = {
  pulmoai: {
    key: "pulmoai",
    term: "PulmoAI",
    plain: "This tool, which checks chest CT images for signs of lung cancer.",
    where: "Site-wide navigation, headings, and reports",
  },
  ct_slice: {
    key: "ct_slice",
    term: "CT slice",
    plain: "A single flat, black-and-white X-ray picture cut across the chest.",
    where: "Upload, viewer, help text, and report",
  },
  scan_check: {
    key: "scan_check",
    term: "Scan check (gatekeeper)",
    plain: "An automatic safety check that makes sure the uploaded image is a valid chest CT scan before reading it.",
    where: "Upload errors, results status, and help drawer",
  },
  ai_models: {
    key: "ai_models",
    term: "Group of three AI models (ensemble)",
    plain: "Three separate computer programs look at the same scan and combine their answers.",
    where: "Analysis details, architecture, and reports",
  },
  confidence: {
    key: "confidence",
    term: "Confidence",
    plain: "How strongly the computer leans toward its answer. A high number does not mean a certain medical answer.",
    where: "Results card, confidence box, and report",
  },
  malignant: {
    key: "malignant",
    term: "Malignant",
    plain: "A finding that looks like cancer. Only a doctor and further tests can confirm this.",
    where: "Results badge, cancer cards, and report",
  },
  benign: {
    key: "benign",
    term: "Benign",
    plain: "A spot that does not look like cancer. It still needs a doctor to check and follow up.",
    where: "Benign nodule check and benchmarks",
  },
  normal: {
    key: "normal",
    term: "Normal (healthy lung)",
    plain: "No signs of lung cancer were seen in this image by the tool. A doctor must still review the scan.",
    where: "Results badge, chart, and report",
  },
  adenocarcinoma: {
    key: "adenocarcinoma",
    term: "Adenocarcinoma",
    plain: "A common type of lung cancer that often grows near the outer edges of the lungs.",
    where: "Results, sample scans, chart, and cancer guide",
  },
  squamous: {
    key: "squamous",
    term: "Squamous cell carcinoma",
    plain: "A type of lung cancer that often starts in the larger breathing tubes inside the chest.",
    where: "Results, sample scans, chart, and cancer guide",
  },
  large_cell: {
    key: "large_cell",
    term: "Large cell carcinoma",
    plain: "A fast-growing type of lung cancer whose cells do not look like the other two main types.",
    where: "Results, sample scans, chart, and cancer guide",
  },
  nodule: {
    key: "nodule",
    term: "Nodule",
    plain: "A small round spot seen on a lung scan. Many spots are not cancer, so doctors check them carefully.",
    where: "Benign check and hero cards",
  },
  heatmap: {
    key: "heatmap",
    term: "Highlight map (heatmap)",
    plain: "A colored picture placed over the scan showing which spots affected the main model's score most. It does not outline a tumor.",
    where: "Where the model looked panel and report",
  },
  sensitivity: {
    key: "sensitivity",
    term: "Cancers found (sensitivity)",
    plain: "Out of all real cancer scans in a test, how many the tool caught.",
    where: "Hero metrics and test results",
  },
  specificity: {
    key: "specificity",
    term: "Healthy scans recognized (specificity)",
    plain: "Out of all real healthy scans in a test, how many the tool rightly marked as normal.",
    where: "Test results",
  },
  accuracy: {
    key: "accuracy",
    term: "Overall right answers (accuracy)",
    plain: "The share of test scans where the tool picked the right label.",
    where: "Hero metrics and test results",
  },
  precision: {
    key: "precision",
    term: "When it says X, how often it is right (precision)",
    plain: "Out of all scans the tool gave a label to, how many truly had that label.",
    where: "Test results table",
  },
  auc: {
    key: "auc",
    term: "Sorting score (AUC)",
    plain: "A score from 0 to 1 showing how well the tool ranks one group above another. 0.5 is like flipping a coin; 1.0 is perfect.",
    where: "Technical details in test results",
  },
  macro_f1: {
    key: "macro_f1",
    term: "Balanced score (Macro F1)",
    plain: "An average score across all groups that treats small and large groups equally. Higher is better, up to 100%.",
    where: "Technical details in test results",
  },
  multi_view: {
    key: "multi_view",
    term: "Five slightly changed copies (5-view TTA)",
    plain: "The tool checks the same scan five times with small changes like a flip, zoom, and brightness shift, then averages the answers.",
    where: "Technical details and how it works page",
  },
  contrast_boost: {
    key: "contrast_boost",
    term: "Contrast boost (CLAHE)",
    plain: "An image step that makes faint gray differences inside the lungs easier to see.",
    where: "Viewer controls and how it works page",
  },
  calibration: {
    key: "calibration",
    term: "Score honesty check (calibration)",
    plain: "A check comparing how sure the tool says it is against how often it was actually right in past tests.",
    where: "Technical details in reliability results",
  },
  ece: {
    key: "ece",
    term: "Average confidence gap (ECE)",
    plain: "The average gap between the tool's confidence and how often it was right. Closer to 0% is better.",
    where: "Technical details in reliability results",
  },
  radiologist: {
    key: "radiologist",
    term: "Chest scan doctor (radiologist)",
    plain: "A doctor trained to read medical scans like CT images.",
    where: "Results warnings, banners, and reports",
  },
  biopsy: {
    key: "biopsy",
    term: "Tissue test (biopsy)",
    plain: "A medical test where a doctor checks a tiny sample of tissue under a microscope to confirm cancer.",
    where: "Cancer guide and report notes",
  },
  prediction_set: {
    key: "prediction_set",
    term: "Possible results list (prediction set)",
    plain: "A short list of lung groups that could still match this scan. More than one item means the tool could not narrow it down to one choice.",
    where: "Results card, test results, and summary report",
  },
  cutoff: {
    key: "cutoff",
    term: "Cutoff",
    plain: "The score line where the tool switches between calling a scan healthy or cancer-like. Raising it misses more cancers; lowering it raises more false alarms.",
    where: "Explore the cutoff panel, test results, and summary report",
  },
  roc_curve: {
    key: "roc_curve",
    term: "Trade-off chart (ROC curve)",
    plain: "A chart showing how catching more cancer scans trades off against wrongly flagging healthy scans as you move the cutoff.",
    where: "Explore the cutoff panel and test results",
  },
  false_alarm: {
    key: "false_alarm",
    term: "False alarm",
    plain: "A healthy scan that the tool flagged as cancer-like.",
    where: "Explore the cutoff panel and 1,000-scan example",
  },
};
