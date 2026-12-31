/**
 * PulmoVision AI - Domain Constants & Clinical Knowledge Base
 */

import { SampleScan, ClinicalProfile, DiagnosticClass } from "@/types/medical";

export const SAMPLE_SCANS: SampleScan[] = [
  {
    id: "sample_adeno",
    title: "Adenocarcinoma",
    category: "Outer lung cancer type",
    patientId: "CT-AD-1092",
    path: "/samples/adenocarcinoma.png",
    histology: "Spot near the outer edge of the lung with uneven edges",
    verifiedGroundTruth: "Adenocarcinoma"
  },
  {
    id: "sample_squamous",
    title: "Squamous Cell",
    category: "Airway lung cancer type",
    patientId: "CT-SQ-0312",
    path: "/samples/squamous_cell.png",
    histology: "Spot near the main breathing tube in the center of the chest",
    verifiedGroundTruth: "Squamous Cell Carcinoma"
  },
  {
    id: "sample_large",
    title: "Large Cell",
    category: "Fast-growing lung cancer type",
    patientId: "CT-LC-0841",
    path: "/samples/large_cell.png",
    histology: "Large lump in the lung with darker tissue at the center",
    verifiedGroundTruth: "Large Cell Carcinoma"
  },
  {
    id: "sample_normal",
    title: "Normal (Healthy)",
    category: "No cancer pattern seen",
    patientId: "CT-NL-0054",
    path: "/samples/normal_lung.png",
    histology: "Air spaces in both lungs look open with no unusual spots",
    verifiedGroundTruth: "Normal (Healthy Lung)"
  }
];

export const CLINICAL_PROFILES: Record<DiagnosticClass, ClinicalProfile> = {
  "Adenocarcinoma": {
    subtype: "A common type of lung cancer",
    location: "Usually near the outer edges of the lungs",
    hallmarks: "Faint hazy patches, uneven edges, or pulling near the lung lining.",
    risk_level: "Looks like cancer - ask a doctor",
    recommended_action: "A chest doctor should review this scan and decide whether follow-up imaging, lab tests, or a tissue test (biopsy) is needed.",
    zero_missed_status: "In the earlier 315-scan test, 99.62% of cancer scans were found. This is not a promise for new scans."
  },
  "Large Cell Carcinoma": {
    subtype: "A fast-growing type of lung cancer",
    location: "Can appear near the outer edge or center of the lung",
    hallmarks: "Large mass with a darker center that does not match the other two main types.",
    risk_level: "Looks like cancer - ask a doctor soon",
    recommended_action: "A cancer care team should review this scan promptly and decide on next steps.",
    zero_missed_status: "In the earlier 315-scan test, 99.62% of cancer scans were found. This is not a promise for new scans."
  },
  "Squamous Cell Carcinoma": {
    subtype: "A type of lung cancer linked to larger breathing tubes",
    location: "Usually near the center breathing tubes of the chest",
    hallmarks: "Hollow spot near the center airway that can narrow or block air flow.",
    risk_level: "Looks like cancer - ask a doctor",
    recommended_action: "A chest doctor should review this scan and decide if an airway check or breathing test is needed.",
    zero_missed_status: "In the earlier 315-scan test, 99.62% of cancer scans were found. This is not a promise for new scans."
  },
  "Normal (Healthy Lung)": {
    subtype: "No cancer pattern seen by the tool",
    location: "Both lungs",
    hallmarks: "Both lung areas look open with normal branching lines and sharp edges.",
    risk_level: "No cancer pattern seen - still needs doctor review",
    recommended_action: "A doctor should still review this scan before making any health decision.",
    zero_missed_status: "In the earlier 315-scan test, healthy scans had 100.00% precision. This is not a promise for new scans."
  }
};

export const BENCHMARK_EVOLUTION = [
  { iteration: "v1", name: "First simple model", accuracy: "72.06% (227/315)", recall: "84.67%", missed: "12 scans", status: "Too many missed cancers" },
  { iteration: "v2", name: "Xception (1 view)", accuracy: "72.06% (227/315)", recall: "87.35%", missed: "7 scans", status: "Mixed up cancer types often" },
  { iteration: "v3", name: "Xception (5 views)", accuracy: "75.24% (237/315)", recall: "88.51%", missed: "5 scans", status: "Checking 5 copies helped (+3.18%)" },
  { iteration: "v4", name: "Xception (adjusted weights)", accuracy: "78.73% (248/315)", recall: "91.19%", missed: "4 scans", status: "Better balance lifted score (+3.49%)" },
  { iteration: "v5", name: "EfficientNetV2-S (5 views)", accuracy: "78.41% (247/315)", recall: "94.25%", missed: "3 scans", status: "Better at mixed spot sizes" },
  { iteration: "v6", name: "Two models together (55% + 45%)", accuracy: "86.03% (271/315)", recall: "97.32%", missed: "2 scans", status: "Two models worked better (+7.62%)" },
  { iteration: "v7", name: "DenseNet121 with contrast boost", accuracy: "86.67% (273/315)", recall: "98.85%", missed: "1 scan", status: "Easier to see faint gray spots" },
  { iteration: "v8 Final", name: "Three models together (10% + 30% + 60%)", accuracy: "90.16% (284/315)", recall: "99.62%", missed: "0 (none in test)", status: "Earlier 315-scan test best result" }
];
