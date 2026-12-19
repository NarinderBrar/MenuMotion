// Evidence labels are evidence-derived and read-only; display names must stay plain language.
import type { EvidenceLabel } from "../../spec-types/src/generated.ts";

export type { EvidenceLabel };

export const EVIDENCE_LABELS: readonly EvidenceLabel[] = [
  "recorded_data",
  "model_output",
  "illustration",
  "ai_illustration",
];

export const EVIDENCE_LABEL_TEXT: Readonly<Record<EvidenceLabel, string>> = {
  recorded_data: "Recorded data",
  model_output: "Model output",
  illustration: "Illustration",
  ai_illustration: "AI illustration",
};

export type EvidenceTone = "recorded" | "model" | "illustration" | "ai";

const EVIDENCE_TONE: Readonly<Record<EvidenceLabel, EvidenceTone>> = {
  recorded_data: "recorded",
  model_output: "model",
  illustration: "illustration",
  ai_illustration: "ai",
};

export function evidenceTone(label: EvidenceLabel): EvidenceTone {
  return EVIDENCE_TONE[label];
}

export function evidenceLabelText(label: EvidenceLabel): string {
  return EVIDENCE_LABEL_TEXT[label];
}

export function isEvidenceLabel(value: unknown): value is EvidenceLabel {
  return (
    typeof value === "string" &&
    (EVIDENCE_LABELS as readonly string[]).includes(value)
  );
}
