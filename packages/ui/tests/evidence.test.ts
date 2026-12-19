import test from "node:test";
import assert from "node:assert/strict";
import {
  EVIDENCE_LABELS,
  EVIDENCE_LABEL_TEXT,
  evidenceLabelText,
  evidenceTone,
  isEvidenceLabel,
} from "../src/evidence.ts";

test("every evidence label has non-empty text and a tone", () => {
  for (const label of EVIDENCE_LABELS) {
    assert.equal(typeof evidenceLabelText(label), "string");
    assert.notEqual(evidenceLabelText(label).trim(), "");
    assert.equal(typeof evidenceTone(label), "string");
  }
});
test("the four evidence tones are distinct", () => {
  const tones = EVIDENCE_LABELS.map(evidenceTone);
  assert.equal(new Set(tones).size, 4);
});
test("display text has exactly the four evidence labels", () => {
  assert.deepEqual(
    Object.keys(EVIDENCE_LABEL_TEXT).sort(),
    [...EVIDENCE_LABELS].sort(),
  );
});
test("isEvidenceLabel accepts the four values and rejects others", () => {
  for (const label of EVIDENCE_LABELS) {
    assert.equal(isEvidenceLabel(label), true);
  }
  for (const value of ["recorded", "", null, 3, "Recorded data"]) {
    assert.equal(isEvidenceLabel(value), false);
  }
});
