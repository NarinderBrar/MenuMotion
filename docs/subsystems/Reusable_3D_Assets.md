# Reusable 3D assets

Detailed Blender scenes that show the same subject share one asset. The asset is
specified once, built once in the offline Blender sandbox, measured on its exported
file, and placed by each scene with `asset("id")`. Each scene adds its own camera,
lighting and motion. Plan: [Detailed Blender Quality and Token Efficiency Plan](../Detailed_Blender_Quality_and_Token_Efficiency_Plan.md), Phase 7.

## Flow

1. **Subjects.** During Detailed generation, an object named in at least two Blender
   scene directions becomes a subject. Names are compared case- and
   punctuation-insensitively, and a project gets at most two assets
   (`planner/assets.py:subjects`).
2. **Specification** (`asset-spec-v1`, one call). This returns an `AssetSpec`: parts,
   materials, unit and measurable `GeometryRequirement`s. `ground()` then applies fixed
   checks. Cited evidence IDs must belong to the subject's scenes, and a sourced value
   must appear as a number in that evidence. Otherwise the value is marked
   illustrative and a `missing` line records the gap. The status is `source_derived`
   only when a requirement is still cited after these checks.
3. **Builder** (`asset-build-v1`, one call, one candidate). This returns
   `build_asset(bpy)` code, which is checked by `check_asset_code`. That check uses
   the scene checker's rules, with no camera requirement and no on-screen text.
4. **Build and inspection** (`blender_asset` adapter, `menumotion-blender:local`). The
   harness runs the builder, keeps only the declared part meshes, and exports one GLB.
   It then resets Blender and imports that GLB, so every measurement describes the
   exported file. It records part presence, materials, length, outer and inner
   diameter, and wall thickness. Bore and inner-wall checks use BVH ray casts from the
   axis. It also renders four camera-only views: overall, side, along the axis, and an
   end close-up. The report is bound to the GLB's SHA-256.
5. **Record.** A `storyboard.assets[]` `AssetRecord` holds the spec, identity, GLB,
   source, report, views, request IDs, the scenes that plan to use it, and a status.
   An asset is `ready` only when every measurement passes and it is within 1,000,000
   triangles. Otherwise it is `failed` with a reason, and its scenes generate without
   it, exactly as before.
6. **Scenes.** Ready assets for a Blender scene go into its code context, with
   `asset` added to `allowed_calls`. `CodeScene.assets` lists only the assets the code
   actually calls. `asset(id)` returns an empty root whose children share the library
   meshes, so the geometry stays identical in every shot.

Identity is `content_hash(spec, builder version)`. Cameras, narration and scene code
are not part of it, so regenerating a scene or editing its camera never rebuilds the
mesh. Both calls go through the gateway cache, so a scoped retry repeats no completed
call.

## Trust boundaries

- Generated scene code never opens files. `BlenderCodeAdapter.validate` requires
  `spec.inputs` to equal the declared asset GLBs exactly. The sandbox rejects
  undeclared, missing, symlinked, oversized or digest-mismatched files, and the harness
  checks digests again before importing.
- Production render tickets (`render_jobs.resolve_inputs`) accept only private,
  project-owned artifacts with producer `asset-build-v1` and type `model/gltf-binary`,
  up to 24 MB.
- Model calls stay host-side, inside the existing gateway and routing. The API and
  workers only run deterministic jobs. Nothing runs `code3d`, starts an agent loop or
  opens a provider client.
- `routing.json` `reusable_assets` (default `true`) turns the path on. It is not part
  of cache identity.

## Supported scope

| Route | Status |
| --- | --- |
| Mechanical (procedural builder) | Implemented and covered by sandbox tests: a hollow tube passes, a solid tube fails its bore check, and one GLB is reused by two shots with different cameras. |
| Molecular (`planner/structures.py`) | Deterministic converter only. Atoms come from PDB/XYZ coordinates (Å → nm) and bonds only from PDB `CONECT` records. A sandbox test converts water. No intake route supplies structure files yet. |
| Organic / reviewed meshes | Not implemented. The loader accepts any validated GLB with declared parts, but there is no reviewed-mesh upload or provenance route. |
| Deformation, rigs, shape keys, cutaway variants | Not supported. Instances animate only the root transform. |

## Token attribution

The usage response's `attribution.assets` reports, for each asset: tokens (spec plus
builder, counted once), build attempts, status, scientific status and the scenes using
it. Asset request IDs are never copied into scene generation records, so shared work
is never counted once per scene.

## Provenance

These mechanisms were adapted from 3DCodeFactory, revision
`a4e50136f4b971c00cac5fb7fbe1d481fe0d1f07` (Apache License 2.0,
<https://github.com/3DCodeFactory/3DCodeFactory>):

- `assets/prompts/P08-A.txt`: editable construction with retained deliverables.
  Here, one bounded builder call with the source, GLB and report retained as
  artifacts.
- `assets/prompts/P09.txt`: camera-only inspection views of an immutable artifact.
  Here, four fixed views of the re-imported GLB.
- `assets/prompts/P10.txt`: separating "feature missing" from "region not visible".
  Here, the `insufficient_evidence` measurement status.
- `assets/prompts/P11.txt`: measure live scene state rather than source names. Here,
  the deterministic measurements on the exported file.
- `src/code3dfactory/validation.py`: missing evidence holds a result rather than
  passing it. Here, `GeometryReport.complete` and `passed`.

No upstream source file was copied. The MenuMotion code is a new implementation of these
ideas. The upstream multi-rollout defaults, reference-image synthesis, judge calls and
training-data admission scoring were deliberately not adopted.
