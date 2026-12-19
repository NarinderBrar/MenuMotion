# Shared contracts

Pydantic models in `python/menumotion_specs/models.py` are the source of truth. The pnpm package exports generated TypeScript types and browser-compatible canonical JSON/hash helpers. The uv package is named `menumotion-specs` and imports as `menumotion_specs`.

```sh
make contracts       # Regenerate JSON Schema and TypeScript
make contracts-check # Fail if either generated artifact has drifted
make check           # Drift, formatting, types and Python/Node tests
```

Commit both `schema/catalog.json` and `src/generated.ts` when models change. Generated files use their generators' formatting and are excluded from the general formatter. The JSON Schema catalog contains `$defs` for all models; a consumer validates a specific contract through its definition, such as `#/$defs/ProjectSpec`. Its `$id` is an identifier, not a network fetch requirement.

## Python

```python
from menumotion_specs import ProjectSpec, load_document, seal, verify_content_hash

project = load_document(ProjectSpec, saved_json)
assert verify_content_hash(project)
updated_project = seal(project)
```

Construct new drafts with the Pydantic models. Defaults are materialized by `model_dump(mode="json")`. `load_document` reads persisted JSON, requires an explicit supported version, rejects duplicate keys/non-JSON numbers and validates the model. A valid model may be an unsealed draft: use `verify_content_hash` when a sealed document is required.

The contract catalog covers the research brief, evidence pack, video scenes/storyboard, lab chapters/lab, page, project revision, render spec, job envelope, issues, checks and estimates. Nested source anchors identify either an exact page/quote and manuscript hash, or a dataset hash and columns. A complete `ProjectSpec` validates these references, scene ordering, lab controls/presets, chart columns and parameter provenance. Dataset units must be explicit, using `1` for dimensionless fields. A simulator requires a model version and reference cases; it remains scientifically unvalidated until its reference checks pass.

These models validate structure and the relationships available in a project. Adapter catalogs still validate template availability and parameter schemas. Quote verification, evidence-label consistency, real artifact visibility/ownership, content sanitization and approval/publication gates remain separate pipeline checks. Text and parameter strings are data and must never be evaluated as code. Page sections are typed blocks, not generated HTML.

## TypeScript and hashing

```ts
import type { ProjectSpec } from "@menumotion/spec-types";
import {
  canonicalJson,
  contentHash,
  specContentHash,
} from "@menumotion/spec-types";

const json = canonicalJson({ b: 1, a: 2 }); // {"a":2,"b":1}
const hash = await contentHash({ b: 1, a: 2 });
```

TypeScript types do not perform runtime validation or fill defaults. Hash server-normalized JSON with all defaults materialized, as in `fixtures/project-v1.json`. Do not hash a partial client form and expect it to equal a normalized persisted spec.

Both languages implement [RFC 8785 canonical JSON](https://www.rfc-editor.org/rfc/rfc8785) and SHA-256 over UTF-8, returning `sha256:<64 lowercase hex digits>`. Object keys use UTF-16 ordering, negative zero becomes zero, and Unicode is not normalized. Values must be JSON data with valid Unicode and finite numbers whose absolute value is no greater than `9007199254740991`. Larger exact quantities belong in strings with explicit units. This subset avoids Python/JavaScript integer disagreement. Shared vectors check numeric edge cases, escaping, Unicode ordering and normalization behavior in both runtimes.

`content_hash` is computed without its own root field. Nested hashes remain part of the parent payload. Seal changed children first and then their parents; an altered nested object invalidates its parent hash. IDs, revisions, schema versions and source anchors participate in the hash. Hash equality is a content check, not authorization or scientific approval.

## Schema version and migration policy

Specification documents and job envelopes carry `schema_version: "1.0.0"`. Embedded values such as issues and estimates inherit their enclosing document's version. Defaults allow constructing a new v1 model; persisted readers must use an explicit version through `load_document`.

- Persisted readers reject missing, older or newer versions instead of guessing or silently upgrading them.
- Any change to serialized fields, defaults, validation meaning or hash rules requires a new schema version. Documentation-only changes do not.
- A future version adds a named, deterministic migration from a supported older version, with source/destination fixtures and tests. V1 has no previous supported version, so no migration is implemented yet.
- A migration preserves the original snapshot and hash, writes a new project revision with the old hash as `parent_hash`, validates against the destination schema, and seals children before the parent. Never rewrite approved or published snapshots in place; approval invalidation follows the normal revision rules.

## Fixtures

`project-v1.json` is a private synthetic Janus example, anchored to the fixture's actual manuscript/data hashes. It exercises a model-output chart and data explorer. It is a contract fixture, not the evaluation answer key, an approved storyboard, or proof that an adapter template is implemented. `job-v1.json` exercises the Three.js job envelope. `hash-vectors.json` contains manually specified canonical strings and their independently calculated SHA-256 digests.
