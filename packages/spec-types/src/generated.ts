/* Generated from Pydantic. Run make contracts; do not edit. */

export type SpecCatalog =
  | CodeScene
  | StyleGuide
  | ResearchBrief
  | EvidencePack
  | SceneSpec
  | StoryboardSpec
  | LabSpec
  | LabChapterSpec
  | PageSpec
  | ProjectSpec
  | JobEnvelope
  | RenderSpec
  | Issue
  | Estimate
  | Check;
export type Adapter = "manim_code" | "blender_code";
/**
 * @maxItems 4
 */
export type Assets =
  | []
  | [AssetInstance]
  | [AssetInstance, AssetInstance]
  | [AssetInstance, AssetInstance, AssetInstance]
  | [AssetInstance, AssetInstance, AssetInstance, AssetInstance];
export type AssetId = string;
export type Name = string;
export type Sha256 = string;
export type Visibility = "private" | "public";
export type Identity = string;
/**
 * @minItems 1
 * @maxItems 16
 */
export type Parts =
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string, string, string]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ];
export type Attempts = number;
export type Code = string;
export type CodeHash = string;
export type ItemId = string;
export type Reason = string;
export type Status = "shown" | "adapted" | "omitted";
/**
 * @maxItems 96
 */
export type Coverage = FigureCoverage[];
export type DurationS = number;
/**
 * @minItems 1
 * @maxItems 64
 */
export type Facts = [string, ...string[]];
export type Adapter1 = "manim" | "matplotlib" | "blender";
export type JsonValue =
  | boolean
  | number
  | string
  | JsonValue[]
  | {
      [k: string]: JsonValue;
    }
  | null;
export type Template = string;
export type Description = string;
export type FigureId = string;
export type Id = string;
export type Kind = "panel" | "object" | "arrow" | "label" | "axis" | "scale" | "colour" | "process";
/**
 * @maxItems 96
 */
export type Inventory = FigureInventoryItem[];
/**
 * @maxItems 12
 */
export type QaNotes =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string];
export type RenderStyle = "shaded" | "realistic";
/**
 * @maxItems 12
 */
export type RequestIds =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string];
export type Background = string;
export type Direction = string;
export type Font = "DejaVu Sans" | "DejaVu Serif" | "DejaVu Sans Mono";
export type Foreground = string;
/**
 * @minItems 2
 * @maxItems 6
 */
export type Palette =
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string];
export type ContentHash = string | null;
/**
 * @minItems 1
 */
export type EvidenceIds = [string, ...string[]];
export type Text = string;
export type Findings = Finding[];
export type Limitations = string[];
export type Method = string;
export type Problem = string;
export type SchemaVersion = "1.0.0";
export type UnresolvedQuestions = string[];
export type ContentHash1 = string | null;
export type EvidenceLabel = "recorded_data" | "model_output" | "illustration" | "ai_illustration";
export type Id1 = string;
export type Kind1 = "claim";
export type QuoteVerified = boolean;
export type ArtifactHash = string;
export type Kind2 = "page";
export type Page = number;
export type Quote = string;
export type Statement = string;
export type Caption = string;
export type EvidenceLabel1 = "recorded_data" | "model_output" | "illustration" | "ai_illustration";
export type Id2 = string;
export type Kind3 = "figure";
export type Expression = string;
export type Id3 = string;
export type Kind4 = "equation";
export type Description1 = string;
export type EvidenceLabel2 = "recorded_data" | "model_output";
export type Id4 = string;
export type Kind5 = "dataset";
/**
 * @minItems 1
 */
export type Columns = [string, ...string[]];
export type DatasetHash = string;
export type Kind6 = "dataset";
export type Column = string;
/**
 * @minItems 1
 * @maxItems 50
 */
export type Values = [string, ...string[]];
export type Items = (ClaimEvidence | FigureEvidence | EquationEvidence | DatasetEvidence)[];
export type SchemaVersion1 = "1.0.0";
export type Code1 = string;
export type EvidenceIds1 = string[];
export type FieldPath = string;
export type Message = string;
export type Severity = "info" | "warning" | "error" | "critical";
export type Unresolved = Issue[];
export type AlternativeChoice = string | null;
export type ContentHash2 = string | null;
export type Camera = string;
export type Motion = string;
/**
 * @maxItems 20
 */
export type Objects =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string, string, string]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ];
export type Renderer = "manim" | "blender_workbench" | "blender_cycles";
export type RendererReason = string;
export type ThreeDFit = number;
export type VisualIntent = string;
export type EvidenceLabel3 = "recorded_data" | "model_output" | "illustration" | "ai_illustration";
export type Adapter2 = ("manim_code" | "blender_code") | null;
export type Attempts1 = number;
/**
 * @maxItems 96
 */
export type Coverage1 = FigureCoverage[];
/**
 * @maxItems 5
 */
export type History =
  | []
  | [GenerationAttempt]
  | [GenerationAttempt, GenerationAttempt]
  | [GenerationAttempt, GenerationAttempt, GenerationAttempt]
  | [GenerationAttempt, GenerationAttempt, GenerationAttempt, GenerationAttempt]
  | [GenerationAttempt, GenerationAttempt, GenerationAttempt, GenerationAttempt, GenerationAttempt];
export type Attempt = number;
/**
 * @maxItems 4
 */
export type Frames =
  | []
  | [ArtifactRef]
  | [ArtifactRef, ArtifactRef]
  | [ArtifactRef, ArtifactRef, ArtifactRef]
  | [ArtifactRef, ArtifactRef, ArtifactRef, ArtifactRef];
/**
 * @maxItems 20
 */
export type Issues =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string, string, string]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ];
export type Outcome = "static_rejected" | "render_failed" | "qa_rejected" | "accepted";
export type RenderSeconds = number;
export type Seconds = number;
/**
 * @maxItems 96
 */
export type Inventory1 = FigureInventoryItem[];
/**
 * @maxItems 12
 */
export type QaNotes1 =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string];
export type Reason1 = string;
export type RenderHash = string | null;
export type RenderStyle1 = "shaded" | "realistic";
/**
 * @maxItems 24
 */
export type RequestIds1 = string[];
export type ReviewStatus = ("passed" | "needs_review" | "unavailable") | null;
export type Route = "generated" | "fallback" | "template";
export type SelectedAttempt = number | null;
export type Id5 = string;
export type End = number;
export type Source = "voiceover" | "script" | "silent";
export type Start = number;
export type Text1 = string;
export type At = number;
/**
 * @minItems 1
 */
export type Items1 = [string, ...string[]];
export type Kind7 = "text" | "flow_chain" | "caption" | "citation";
export type Overlays = Overlay[];
export type Presentation = ("text" | "manim" | "blender_shaded" | "blender_realistic") | null;
export type SchemaVersion2 = "1.0.0";
export type Anchor = PageAnchor | DatasetAnchor;
export type EvidenceId = string;
export type Sources = SourceRef[];
export type Title = string;
export type Unresolved1 = Issue[];
export type Adapter3 =
  | "matplotlib"
  | "manim"
  | "manim_code"
  | "threejs"
  | "blender"
  | "blender_code"
  | "blender_asset"
  | "compositor";
export type Template1 = string;
/**
 * @maxItems 8
 */
export type Assets1 =
  | []
  | [AssetRecord]
  | [AssetRecord, AssetRecord]
  | [AssetRecord, AssetRecord, AssetRecord]
  | [AssetRecord, AssetRecord, AssetRecord, AssetRecord]
  | [AssetRecord, AssetRecord, AssetRecord, AssetRecord, AssetRecord]
  | [AssetRecord, AssetRecord, AssetRecord, AssetRecord, AssetRecord, AssetRecord]
  | [AssetRecord, AssetRecord, AssetRecord, AssetRecord, AssetRecord, AssetRecord, AssetRecord]
  | [AssetRecord, AssetRecord, AssetRecord, AssetRecord, AssetRecord, AssetRecord, AssetRecord, AssetRecord];
export type BuilderVersion = string;
export type Id6 = string;
export type Identity1 = string;
export type Reason2 = string;
export type AssetSha256 = string;
export type Complete = boolean;
/**
 * @maxItems 16
 */
export type Measurements =
  | []
  | [GeometryMeasurement]
  | [GeometryMeasurement, GeometryMeasurement]
  | [GeometryMeasurement, GeometryMeasurement, GeometryMeasurement]
  | [GeometryMeasurement, GeometryMeasurement, GeometryMeasurement, GeometryMeasurement]
  | [GeometryMeasurement, GeometryMeasurement, GeometryMeasurement, GeometryMeasurement, GeometryMeasurement]
  | [
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement
    ]
  | [
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement
    ]
  | [
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement
    ]
  | [
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement
    ]
  | [
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement
    ]
  | [
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement
    ]
  | [
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement
    ]
  | [
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement
    ]
  | [
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement
    ]
  | [
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement
    ]
  | [
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement,
      GeometryMeasurement
    ];
export type Expected = number | null;
export type Note = string;
export type Observed = number | null;
export type RequirementId = string;
export type Status1 = "pass" | "fail" | "insufficient_evidence";
/**
 * @maxItems 64
 */
export type Parts1 = string[];
export type Passed = boolean;
/**
 * @minItems 3
 * @maxItems 3
 */
export type Size = [number, number, number];
export type Triangles = number;
export type Unit = "nm" | "um" | "mm" | "m";
/**
 * @maxItems 8
 */
export type RequestIds2 =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string];
/**
 * @maxItems 64
 */
export type Scenes = string[];
export type Id7 = string;
export type Kind8 = "mechanical" | "organic" | "molecular" | "schematic";
/**
 * @maxItems 8
 */
export type Missing =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string];
/**
 * @minItems 1
 * @maxItems 16
 */
export type Parts2 =
  | [AssetPart]
  | [AssetPart, AssetPart]
  | [AssetPart, AssetPart, AssetPart]
  | [AssetPart, AssetPart, AssetPart, AssetPart]
  | [AssetPart, AssetPart, AssetPart, AssetPart, AssetPart]
  | [AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart]
  | [AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart]
  | [AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart]
  | [AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart]
  | [AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart, AssetPart]
  | [
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart
    ]
  | [
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart
    ]
  | [
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart
    ]
  | [
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart
    ]
  | [
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart
    ]
  | [
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart,
      AssetPart
    ];
export type Material = string;
export type Name1 = string;
export type Role = string;
/**
 * @minItems 1
 * @maxItems 16
 */
export type Requirements =
  | [GeometryRequirement]
  | [GeometryRequirement, GeometryRequirement]
  | [GeometryRequirement, GeometryRequirement, GeometryRequirement]
  | [GeometryRequirement, GeometryRequirement, GeometryRequirement, GeometryRequirement]
  | [GeometryRequirement, GeometryRequirement, GeometryRequirement, GeometryRequirement, GeometryRequirement]
  | [
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement
    ]
  | [
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement
    ]
  | [
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement
    ]
  | [
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement
    ]
  | [
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement
    ]
  | [
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement
    ]
  | [
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement
    ]
  | [
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement
    ]
  | [
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement
    ]
  | [
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement
    ]
  | [
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement,
      GeometryRequirement
    ];
export type Axis = "x" | "y" | "z";
/**
 * @maxItems 8
 */
export type EvidenceIds2 =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string];
export type Id8 = string;
export type Kind9 = "part_present" | "dimension" | "opening" | "material";
export type Material1 = string | null;
export type Measure = ("length" | "outer_diameter" | "inner_diameter" | "wall_thickness") | null;
export type Part = string;
export type Tolerance = number;
export type Value = number | null;
/**
 * @maxItems 16
 */
export type Sources1 =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string, string, string]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ];
export type Status2 = "source_derived" | "computed" | "illustrative";
export type Subject = string;
export type Unit1 = "nm" | "um" | "mm" | "m";
export type Status3 = "ready" | "failed";
/**
 * @maxItems 4
 */
export type Views =
  | []
  | [ArtifactRef]
  | [ArtifactRef, ArtifactRef]
  | [ArtifactRef, ArtifactRef, ArtifactRef]
  | [ArtifactRef, ArtifactRef, ArtifactRef, ArtifactRef];
export type ContentHash3 = string | null;
export type FigureId1 = string;
export type Kind10 =
  | "unclassified"
  | "spatial_3d"
  | "mechanism_2d"
  | "equation"
  | "quantitative_plot"
  | "network"
  | "observation"
  | "mixed"
  | "microscopy"
  | "scientific_imaging"
  | "apparatus"
  | "pipeline"
  | "structure_3d"
  | "spatial_field"
  | "heatmap"
  | "signal"
  | "table"
  | "geographic"
  | "image_comparison";
export type NeedsSourceData = boolean;
export type Reason3 = string;
export type Renderer1 = "blender" | "manim" | "matplotlib" | "source_image";
/**
 * @maxItems 12
 */
export type RequiredActions =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string];
export type Uncertainty = string;
/**
 * @maxItems 20
 */
export type VisibleObjects =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string, string, string]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ]
  | [
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string,
      string
    ];
export type Assessments = FigureAssessment[];
export type Alternative = ("exclude" | "animate" | "animate_original" | "enhance" | "original") | null;
export type Assumptions = string[];
export type Category =
  | "unclassified"
  | "spatial_3d"
  | "mechanism_2d"
  | "equation"
  | "quantitative_plot"
  | "network"
  | "observation"
  | "mixed"
  | "microscopy"
  | "scientific_imaging"
  | "apparatus"
  | "pipeline"
  | "structure_3d"
  | "spatial_field"
  | "heatmap"
  | "signal"
  | "table"
  | "geographic"
  | "image_comparison";
export type ContentHash4 = string | null;
export type Fidelity = "source_preserving" | "data_derived" | "model_derived" | "illustrative";
export type FigureId2 = string;
export type ImageHash = string;
export type MissingInputs = string[];
export type Actions = string[];
export type Adapter4 =
  | "matplotlib"
  | "manim"
  | "manim_code"
  | "threejs"
  | "blender"
  | "blender_code"
  | "blender_asset"
  | "compositor";
export type AdapterVersion = string;
export type EndS = number;
export type SceneHash = string;
export type SceneId = string;
export type StartS = number;
export type Template2 = string;
export type Production = FigureProductionBinding[];
export type ProposedTreatment = "exclude" | "animate" | "animate_original" | "enhance" | "original";
export type Readiness =
  | "ready_for_review"
  | "excluded"
  | "missing_input"
  | "unavailable_capability"
  | "unsupported_request"
  | "treatment_mismatch";
export type RequestedTreatment = "exclude" | "animate" | "animate_original" | "enhance" | "original";
export type SchemaVersion3 = "1.0.0";
export type Sources2 = SourceRef[];
export type ViewerGoal = string;
export type Proposals = FigureProposal[];
export type Version = "figure-workflow-v1";
export type ProductionStyle = ("basic" | "detailed") | null;
/**
 * @minItems 1
 */
export type Scenes1 = [SceneSpec, ...SceneSpec[]];
export type SchemaVersion4 = "1.0.0";
export type Assumptions1 = string[];
export type Chart = string | null;
export type ContentHash5 = string | null;
export type EvidenceLabel4 = "recorded_data" | "model_output" | "illustration" | "ai_illustration";
export type Id9 = string;
export type SchemaVersion5 = "1.0.0";
export type Sources3 = SourceRef[];
export type Takeaway = string;
export type Title1 = string;
export type Unresolved2 = Issue[];
export type ViewerGoal1 = string;
export type VisibleControls = string[];
export type Chapters = LabChapterSpec[];
export type DatasetId = string;
export type Id10 = string;
export type Title2 = string;
export type X = string;
/**
 * @minItems 1
 */
export type Y = [string, ...string[]];
export type Charts = ChartSpec[];
export type ContentHash6 = string | null;
export type EvidenceLabel5 = "recorded_data" | "model_output" | "illustration" | "ai_illustration";
export type Mode =
  | "data_explorer"
  | "reviewed_simulation"
  | "declarative_simulation"
  | "precomputed_sweep"
  | "generated_module";
export type ModelVersion = string | null;
export type Attempts2 = number;
export type Code2 = string;
export type CodeHash1 = string;
/**
 * @maxItems 32
 */
export type Options = number[];
export type Step = number | null;
export type Widget = "slider" | "number" | "stepper" | "toggle" | "select" | "drag_point";
/**
 * @minItems 1
 * @maxItems 16
 */
export type Outputs =
  | [LabOutput]
  | [LabOutput, LabOutput]
  | [LabOutput, LabOutput, LabOutput]
  | [LabOutput, LabOutput, LabOutput, LabOutput]
  | [LabOutput, LabOutput, LabOutput, LabOutput, LabOutput]
  | [LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput]
  | [LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput]
  | [LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput]
  | [LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput]
  | [LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput, LabOutput]
  | [
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput
    ]
  | [
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput
    ]
  | [
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput
    ]
  | [
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput
    ]
  | [
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput
    ]
  | [
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput,
      LabOutput
    ];
export type EquationId = string;
export type Expression1 = string;
export type Id11 = string;
export type Label = string;
export type Unit2 = string;
/**
 * @maxItems 12
 */
export type QaNotes2 =
  | []
  | [string]
  | [string, string]
  | [string, string, string]
  | [string, string, string, string]
  | [string, string, string, string, string]
  | [string, string, string, string, string, string]
  | [string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string]
  | [string, string, string, string, string, string, string, string, string, string, string, string];
export type Assumed = boolean;
export type Default = number;
export type Id12 = string;
export type Label1 = string;
export type Max = number;
export type Min = number;
export type Source1 = string | null;
export type Unit3 = string;
export type Params3 = Parameter[];
export type Expected1 = number;
export type Metric = string;
export type Source2 = string;
export type Tolerance1 = number;
export type ReferenceCases = ReferenceCase[];
export type SchemaVersion6 = "1.0.0";
export type Seed = number;
export type Template3 = string;
/**
 * @minItems 1
 */
export type Authors = [Author, ...Author[]];
export type Affiliation = string | null;
export type Name2 = string;
export type Id13 = string;
export type Text2 = string;
export type Url = string | null;
export type Citations = Citation[];
export type ContentHash7 = string | null;
export type ArtifactHash1 = string;
export type Attribution = string;
export type Name3 = string;
export type Licenses = License[];
export type Name4 = string;
export type Sha2561 = string;
export type Visibility1 = "public";
export type PublicFiles = PublicFile[];
export type SchemaVersion7 = "1.0.0";
export type EvidenceIds3 = string[];
export type Kind11 = "abstract" | "text" | "video" | "lab" | "figure";
export type Text3 = string;
export type Title3 = string;
export type Sections = PageSection[];
export type Status4 = "synthetic_fixture" | "preprint" | "peer_reviewed" | "unreviewed";
export type Title4 = string;
export type ContentHash8 = string | null;
export type ParentHash = string | null;
export type ProjectId = string;
export type Revision = number;
export type SchemaVersion8 = "1.0.0";
export type Adapter5 =
  | "matplotlib"
  | "manim"
  | "manim_code"
  | "threejs"
  | "blender"
  | "blender_code"
  | "blender_asset"
  | "compositor";
export type AdapterVersion1 = string;
export type Alpha = boolean;
export type AttemptId = string;
export type Inputs = ArtifactRef[];
export type JobId = string;
export type ProjectId1 = string;
export type Quality = "still" | "storyboard" | "preview" | "final";
/**
 * @minItems 2
 * @maxItems 2
 */
export type Resolution = [number, number];
export type Revision1 = number;
export type SchemaVersion9 = "1.0.0";
export type Seed1 = number;
export type Template4 = string;
export type Fps = number;
export type Frames1 = number;
export type Adapter6 =
  | "matplotlib"
  | "manim"
  | "manim_code"
  | "threejs"
  | "blender"
  | "blender_code"
  | "blender_asset"
  | "compositor";
export type AdapterVersion2 = string;
export type Alpha1 = boolean;
export type Inputs1 = ArtifactRef[];
export type Quality1 = "still" | "storyboard" | "preview" | "final";
/**
 * @minItems 2
 * @maxItems 2
 */
export type Resolution1 = [number, number];
export type SchemaVersion10 = "1.0.0";
export type Seed2 = number;
export type Template5 = string;
export type CostUsd = number;
export type Frames2 = number;
export type Pool = "cpu" | "gpu";
export type Seconds1 = number;
export type Code3 = string;
export type Message1 = string;
export type Passed1 = boolean;
export type Severity1 = "info" | "warning" | "error" | "critical";

export interface CodeScene {
  adapter?: Adapter;
  assets?: Assets;
  attempts: Attempts;
  code: Code;
  code_hash: CodeHash;
  coverage?: Coverage;
  duration_s: DurationS;
  facts: Facts;
  fallback: CodeFallback;
  inventory?: Inventory;
  qa_notes?: QaNotes;
  render_style?: RenderStyle;
  request_ids?: RequestIds;
  style: StyleGuide;
}
/**
 * A scene's reference to an immutable asset; the harness stages exactly this file.
 */
export interface AssetInstance {
  asset_id: AssetId;
  glb: ArtifactRef;
  identity: Identity;
  parts: Parts;
}
export interface ArtifactRef {
  name: Name;
  sha256: Sha256;
  visibility?: Visibility;
}
export interface FigureCoverage {
  item_id: ItemId;
  reason?: Reason;
  status: Status;
}
export interface CodeFallback {
  adapter: Adapter1;
  params: Params;
  results_ref?: ArtifactRef | null;
  template: Template;
}
export interface Params {
  [k: string]: JsonValue;
}
export interface FigureInventoryItem {
  description: Description;
  figure_id: FigureId;
  id: Id;
  kind: Kind;
}
export interface StyleGuide {
  background: Background;
  direction: Direction;
  font: Font;
  foreground: Foreground;
  palette: Palette;
}
export interface ResearchBrief {
  content_hash?: ContentHash;
  findings: Findings;
  limitations: Limitations;
  method: Method;
  problem: Problem;
  schema_version?: SchemaVersion;
  unresolved_questions?: UnresolvedQuestions;
}
export interface Finding {
  evidence_ids: EvidenceIds;
  text: Text;
}
export interface EvidencePack {
  content_hash?: ContentHash1;
  items: Items;
  schema_version?: SchemaVersion1;
  unresolved?: Unresolved;
}
export interface ClaimEvidence {
  evidence_label: EvidenceLabel;
  id: Id1;
  kind?: Kind1;
  quote_verified?: QuoteVerified;
  source: PageAnchor;
  statement: Statement;
}
export interface PageAnchor {
  artifact_hash: ArtifactHash;
  kind?: Kind2;
  page: Page;
  quote: Quote;
}
export interface FigureEvidence {
  artifact: ArtifactRef;
  caption: Caption;
  evidence_label: EvidenceLabel1;
  id: Id2;
  kind?: Kind3;
  source: PageAnchor;
}
export interface EquationEvidence {
  expression: Expression;
  id: Id3;
  kind?: Kind4;
  source: PageAnchor;
}
export interface DatasetEvidence {
  description: Description1;
  evidence_label: EvidenceLabel2;
  id: Id4;
  kind?: Kind5;
  source: DatasetAnchor;
  units: Units;
}
export interface DatasetAnchor {
  columns: Columns;
  dataset_hash: DatasetHash;
  kind?: Kind6;
  row_filter?: RowFilter | null;
}
/**
 * Keep only rows whose `column` holds one of `values` (exact text match).
 */
export interface RowFilter {
  column: Column;
  values: Values;
}
export interface Units {
  [k: string]: string;
}
export interface Issue {
  code: Code1;
  evidence_ids?: EvidenceIds1;
  field_path?: FieldPath;
  message: Message;
  severity: Severity;
}
export interface SceneSpec {
  alternative_choice?: AlternativeChoice;
  content_hash?: ContentHash2;
  direction?: SceneDirection | null;
  evidence_label: EvidenceLabel3;
  generation?: GenerationRecord | null;
  id: Id5;
  narration: Narration;
  overlays?: Overlays;
  presentation?: Presentation;
  schema_version?: SchemaVersion2;
  sources: Sources;
  title: Title;
  unresolved?: Unresolved1;
  versions?: Versions;
  visual: Visual | null;
}
/**
 * Content-based production intent for a custom shot, independent of templates.
 */
export interface SceneDirection {
  camera: Camera;
  motion: Motion;
  objects: Objects;
  renderer: Renderer;
  renderer_reason: RendererReason;
  three_d_fit: ThreeDFit;
  visual_intent: VisualIntent;
}
export interface GenerationRecord {
  adapter?: Adapter2;
  attempts: Attempts1;
  coverage?: Coverage1;
  history?: History;
  inventory?: Inventory1;
  inventory_ref?: ArtifactRef | null;
  preview?: ArtifactRef | null;
  qa_notes?: QaNotes1;
  reason?: Reason1;
  render_hash?: RenderHash;
  render_style?: RenderStyle1;
  request_ids?: RequestIds1;
  review_status?: ReviewStatus;
  route: Route;
  selected_attempt?: SelectedAttempt;
}
export interface GenerationAttempt {
  attempt: Attempt;
  frames?: Frames;
  issues?: Issues;
  outcome: Outcome;
  preview?: ArtifactRef | null;
  render_seconds?: RenderSeconds;
  seconds: Seconds;
  source?: ArtifactRef | null;
}
export interface Narration {
  end: End;
  source: Source;
  start: Start;
  text: Text1;
}
export interface Overlay {
  at: At;
  items: Items1;
  kind: Kind7;
}
export interface SourceRef {
  anchor: Anchor;
  evidence_id: EvidenceId;
}
export interface Versions {
  [k: string]: ArtifactRef;
}
export interface Visual {
  adapter: Adapter3;
  params?: Params1;
  results_ref?: ArtifactRef | null;
  template: Template1;
}
export interface Params1 {
  [k: string]: JsonValue;
}
export interface StoryboardSpec {
  assets?: Assets1;
  content_hash?: ContentHash3;
  figure_workflow?: FigureWorkflow | null;
  production_style?: ProductionStyle;
  scenes: Scenes1;
  schema_version?: SchemaVersion4;
  style_guide?: StyleGuide | null;
}
/**
 * A project asset built once and reused by several scenes (plan Phase 7).
 */
export interface AssetRecord {
  builder_version: BuilderVersion;
  glb?: ArtifactRef | null;
  id: Id6;
  identity: Identity1;
  reason?: Reason2;
  report?: GeometryReport | null;
  request_ids?: RequestIds2;
  scenes?: Scenes;
  source?: ArtifactRef | null;
  spec: AssetSpec;
  status: Status3;
  views?: Views;
}
/**
 * Deterministic measurements of the exported asset itself, bound to its hash.
 */
export interface GeometryReport {
  asset_sha256: AssetSha256;
  complete: Complete;
  measurements: Measurements;
  part_materials?: PartMaterials;
  parts: Parts1;
  passed: Passed;
  size: Size;
  triangles: Triangles;
  unit: Unit;
}
export interface GeometryMeasurement {
  expected?: Expected;
  note?: Note;
  observed?: Observed;
  requirement_id: RequirementId;
  status: Status1;
}
export interface PartMaterials {
  /**
   * This interface was referenced by `PartMaterials`'s JSON-Schema definition
   * via the `patternProperty` "^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$".
   */
  [k: string]: string;
}
export interface AssetSpec {
  id: Id7;
  kind: Kind8;
  missing?: Missing;
  parts: Parts2;
  requirements: Requirements;
  sources?: Sources1;
  status: Status2;
  subject: Subject;
  unit: Unit1;
}
/**
 * A named mesh part; the builder must create one mesh object with this name.
 */
export interface AssetPart {
  material: Material;
  name: Name1;
  role: Role;
}
/**
 * One measurable check on the built asset (plan Phase 7, adapted from 3DCodeFactory
 * P11: measure live geometry, never trust names or comments in the source).
 */
export interface GeometryRequirement {
  axis?: Axis;
  evidence_ids?: EvidenceIds2;
  id: Id8;
  kind: Kind9;
  material?: Material1;
  measure?: Measure;
  part: Part;
  tolerance?: Tolerance;
  value?: Value;
}
export interface FigureWorkflow {
  assessments?: Assessments;
  choices: Choices;
  proposals?: Proposals;
  version?: Version;
}
export interface FigureAssessment {
  figure_id: FigureId1;
  kind: Kind10;
  needs_source_data?: NeedsSourceData;
  reason: Reason3;
  renderer: Renderer1;
  required_actions?: RequiredActions;
  uncertainty?: Uncertainty;
  visible_objects?: VisibleObjects;
}
export interface Choices {
  /**
   * This interface was referenced by `Choices`'s JSON-Schema definition
   * via the `patternProperty` "^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$".
   */
  [k: string]: "exclude" | "animate" | "animate_original" | "enhance" | "original";
}
export interface FigureProposal {
  alternative?: Alternative;
  assumptions: Assumptions;
  category: Category;
  content_hash?: ContentHash4;
  fidelity: Fidelity;
  figure_id: FigureId2;
  image_hash: ImageHash;
  missing_inputs: MissingInputs;
  production: Production;
  proposed_treatment: ProposedTreatment;
  readiness: Readiness;
  requested_treatment: RequestedTreatment;
  schema_version?: SchemaVersion3;
  source: PageAnchor;
  sources: Sources2;
  viewer_goal: ViewerGoal;
}
export interface FigureProductionBinding {
  actions: Actions;
  adapter: Adapter4;
  adapter_version: AdapterVersion;
  end_s: EndS;
  params: Params2;
  scene_hash: SceneHash;
  scene_id: SceneId;
  start_s: StartS;
  template: Template2;
}
export interface Params2 {
  [k: string]: JsonValue;
}
export interface LabSpec {
  assumptions: Assumptions1;
  chapters: Chapters;
  charts: Charts;
  constants?: Constants;
  content_hash?: ContentHash6;
  evidence_label: EvidenceLabel5;
  generation?: GenerationRecord | null;
  mode: Mode;
  model_version: ModelVersion;
  module?: GeneratedLabModule | null;
  params: Params3;
  reference_cases: ReferenceCases;
  schema_version?: SchemaVersion6;
  seed: Seed;
  template: Template3;
}
export interface LabChapterSpec {
  chart: Chart;
  content_hash?: ContentHash5;
  evidence_label: EvidenceLabel4;
  id: Id9;
  preset: Preset;
  schema_version?: SchemaVersion5;
  sources: Sources3;
  takeaway: Takeaway;
  title: Title1;
  unresolved?: Unresolved2;
  viewer_goal: ViewerGoal1;
  visible_controls: VisibleControls;
}
export interface Preset {
  [k: string]: number;
}
export interface ChartSpec {
  dataset_id: DatasetId;
  id: Id10;
  title: Title2;
  x: X;
  y: Y;
}
export interface Constants {
  [k: string]: number;
}
export interface GeneratedLabModule {
  attempts: Attempts2;
  code: Code2;
  code_hash: CodeHash1;
  controls: Controls;
  outputs: Outputs;
  qa_notes?: QaNotes2;
}
export interface Controls {
  [k: string]: LabControl;
}
/**
 * This interface was referenced by `Controls`'s JSON-Schema definition
 * via the `patternProperty` "^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$".
 */
export interface LabControl {
  options?: Options;
  step?: Step;
  widget: Widget;
}
export interface LabOutput {
  equation_id: EquationId;
  expression: Expression1;
  id: Id11;
  label: Label;
  unit: Unit2;
}
export interface Parameter {
  assumed?: Assumed;
  default: Default;
  id: Id12;
  label: Label1;
  max: Max;
  min: Min;
  source: Source1;
  unit: Unit3;
}
export interface ReferenceCase {
  expected: Expected1;
  metric: Metric;
  params: Params4;
  source: Source2;
  tolerance: Tolerance1;
}
export interface Params4 {
  [k: string]: number;
}
export interface PageSpec {
  authors: Authors;
  citations: Citations;
  content_hash?: ContentHash7;
  licenses: Licenses;
  public_files: PublicFiles;
  schema_version?: SchemaVersion7;
  sections: Sections;
  status: Status4;
  title: Title4;
}
export interface Author {
  affiliation?: Affiliation;
  name: Name2;
}
export interface Citation {
  id: Id13;
  text: Text2;
  url?: Url;
}
export interface License {
  artifact_hash: ArtifactHash1;
  attribution: Attribution;
  name: Name3;
}
export interface PublicFile {
  name: Name4;
  sha256: Sha2561;
  visibility?: Visibility1;
}
export interface PageSection {
  artifact?: ArtifactRef | null;
  evidence_ids?: EvidenceIds3;
  kind: Kind11;
  text?: Text3;
  title: Title3;
}
export interface ProjectSpec {
  brief: ResearchBrief;
  content_hash?: ContentHash8;
  evidence: EvidencePack;
  lab: LabSpec | null;
  page: PageSpec;
  parent_hash?: ParentHash;
  project_id: ProjectId;
  revision: Revision;
  schema_version?: SchemaVersion8;
  storyboard: StoryboardSpec;
}
export interface JobEnvelope {
  adapter: Adapter5;
  adapter_version: AdapterVersion1;
  alpha: Alpha;
  attempt_id: AttemptId;
  inputs: Inputs;
  job_id: JobId;
  params: Params5;
  project_id: ProjectId1;
  quality: Quality;
  resolution: Resolution;
  results_ref?: ArtifactRef | null;
  revision: Revision1;
  schema_version?: SchemaVersion9;
  seed: Seed1;
  template: Template4;
  timing: Timing;
}
export interface Params5 {
  [k: string]: JsonValue;
}
export interface Timing {
  fps: Fps;
  frames: Frames1;
}
export interface RenderSpec {
  adapter: Adapter6;
  adapter_version: AdapterVersion2;
  alpha: Alpha1;
  inputs: Inputs1;
  params: Params6;
  quality: Quality1;
  resolution: Resolution1;
  results_ref?: ArtifactRef | null;
  schema_version?: SchemaVersion10;
  seed: Seed2;
  template: Template5;
  timing: Timing;
}
export interface Params6 {
  [k: string]: JsonValue;
}
export interface Estimate {
  cost_usd: CostUsd;
  frames: Frames2;
  pool: Pool;
  seconds: Seconds1;
}
export interface Check {
  code: Code3;
  message: Message1;
  passed: Passed1;
  severity?: Severity1;
}
