"""Conservative local intake rules over accepted parser evidence; no provider calls."""

import re
from pathlib import PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from menumotion_api.intake_assumptions import count_units, dataset_label, manuscript_candidate
from menumotion_api.intake_figures import FigureTreatment, extracted_figures
from menumotion_api.planner.contracts import MAX_VIDEO_SECONDS, MIN_VIDEO_SECONDS
from menumotion_api.planner.timing import duration_conflict, total_duration_requests
from menumotion_api.voice_options import NarrationChoice

VERSION = "intake-local-v2"
Role = Literal[
    "manuscript",
    "dataset",
    "figure",
    "instructions",
    "background_references",
    "voiceover",
    "stored_code",
    "supporting_text",
]
Evidence = Literal["recorded_data", "model_output", "illustration"]


class SourceCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    role: Role | None = None
    role_suggestion_decision: Literal["accepted", "rejected"] | None = None
    evidence_label: Evidence | None = None
    units: dict[str, str] = Field(default_factory=dict, max_length=200)
    transcript: str | None = Field(default=None, max_length=100000)
    transcript_reviewed: bool = False


class Outputs(BaseModel):
    """What the author asked for (3.10.1). The research page is optional, ticked by default."""

    model_config = ConfigDict(extra="forbid")
    video: bool = True
    lab: bool = True
    page: bool = True


class Corrections(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    sources: dict[str, SourceCorrection] = Field(default_factory=dict, max_length=200)
    video: str | None = Field(default=None, max_length=50000)
    lab: str | None = Field(default=None, max_length=50000)
    # Author-entered instructions (3.10.2a/b): typed on the check screen, saved like a file.
    page: str | None = Field(default=None, max_length=50000)
    outputs: Outputs | None = None
    duration_s: int | None = Field(
        default=None, ge=int(MIN_VIDEO_SECONDS), le=int(MAX_VIDEO_SECONDS), multiple_of=15
    )
    narration: NarrationChoice | None = None
    figures: dict[str, FigureTreatment] = Field(default_factory=dict, max_length=4800)


# Preference sections that name a coverage element (planner.coverage.ELEMENTS). An
# unticked section is a topic the author left out, as if the prompt said "skip it".
SECTION_ELEMENTS = {
    "Introduction": "context",
    "Research gap": "problem",
    "Objectives": "objective",
    "Methodology": "methodology",
    "Results": "results",
    "Limitations": "limitations",
    "Future work": "impact",
}


def preference_extras(preferences: dict[str, Any]) -> dict[str, Any]:
    """Frozen-report fields from the Preferences step: topics left out and the look."""
    video = preferences.get("research_video")
    if not isinstance(video, dict):
        return {}
    chosen = set(video.get("sections") or [])
    return {
        "omitted_elements": [
            element for section, element in SECTION_ELEMENTS.items() if section not in chosen
        ],
        "look": {
            "look": video.get("look", "surprise"),
            "colour_mood": video.get("colour_mood", "any"),
        },
    }


def text_of(report: dict[str, Any]) -> str:
    return "".join(chunk["text"] for chunk in report.get("chunks", []))


SECTION_NAMES = {
    "video": "video",
    "video instructions": "video",
    "lab": "lab",
    "lab instructions": "lab",
    "interactive lab": "lab",
    "interactive lab instructions": "lab",
    "page": "page",
    "page instructions": "page",
    "research page": "page",
    "research page instructions": "page",
}


def instruction_sections(text: str) -> dict[str, str]:
    """Split instructions into video, lab and page sections.

    Accepts Markdown headings (`## Video instructions`) and the plain headings authors
    write (`Video Instructions:` or `Interactive Lab Instructions:` alone on a line).
    Any other Markdown heading of level 1-2 ends the current section; other plain
    lines are content.
    """
    sections: dict[str, str] = {}
    current = None
    for line in text.splitlines():
        heading = re.match(r"^#{1,2}\s+(.+?)\s*#*\s*$", line)
        plain = None if heading else re.match(r"^\s*([A-Za-z][A-Za-z ]{0,40}?)\s*:\s*$", line)
        match = heading or (
            plain if plain and plain[1].strip().casefold() in SECTION_NAMES else None
        )
        if match:
            name = match[1].strip().rstrip(":").strip().casefold()
            current = SECTION_NAMES.get(name)
            if current:
                sections.setdefault(current, "")
        elif current:
            sections[current] += line + "\n"
    return {key: value.strip() for key, value in sections.items()}


def inferred_role(source: dict[str, Any], report: dict[str, Any]) -> str | None:
    path = PurePosixPath(source["path"])
    if source.get("stored_only"):
        return "stored_code"
    if report.get("kind") == "csv":
        return "dataset"
    if report.get("kind") == "audio":
        return "voiceover"
    if source["mime"] in {"image/png", "image/jpeg"}:
        return "figure"
    if path.name.casefold() in {"manuscript.pdf", "paper.pdf"} and report.get("kind") == "pdf":
        return "manuscript"
    if report.get("kind") == "text":
        if path.name.casefold() in {"instructions.md", "instructions.txt"}:
            return "instructions"
        if path.name.casefold() in {"references.md", "references.txt"}:
            return "background_references"
    return None


def validate_corrections(items: list[dict[str, Any]], corrections: Corrections) -> None:
    if not set(corrections.figures).issubset({figure["id"] for figure in extracted_figures(items)}):
        raise ValueError("Figure choices must refer to extracted figures in this intake")
    known = {str(item["source_id"]): item for item in items}
    if set(corrections.sources) - set(known):
        raise ValueError("Corrections must refer to sources in this intake")
    for identity, change in corrections.sources.items():
        item = known[identity]
        report = item["report"]
        role = change.role
        kind = report.get("kind")
        allowed = {
            "manuscript": kind == "pdf",
            "dataset": kind == "csv",
            "figure": item["mime"] in {"image/png", "image/jpeg"},
            "instructions": kind == "text",
            "background_references": kind == "text",
            "supporting_text": kind in {"text", "pdf"},
            "voiceover": kind == "audio",
            "stored_code": bool(item.get("stored_only")),
        }
        if role and not allowed[role]:
            raise ValueError("The selected role is incompatible with the accepted file type")
        if item.get("stored_only") and role not in {None, "stored_code"}:
            raise ValueError("Uploaded code remains stored only")
        for column, unit in change.units.items():
            stats = report.get("columns", {}).get(column)
            if not stats or stats.get("type") != "DOUBLE":
                raise ValueError("Unit corrections must name a numeric column in this source")
            if not unit or len(unit) > 100 or any(ord(char) < 32 for char in unit):
                raise ValueError(
                    "Enter a nonempty unit of at most 100 characters; use 1 for dimensionless"
                )
        if (change.transcript is not None or change.transcript_reviewed) and kind != "audio":
            raise ValueError("Only audio sources have transcripts")
        if change.evidence_label is not None and kind != "csv" and not allowed["figure"]:
            raise ValueError("Evidence labels apply to datasets and figures")


def evaluate(
    items: list[dict[str, Any]],
    corrections: Corrections,
    preferences: dict[str, Any],
    *,
    synthetic: bool = True,
    data_decisions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """`data_decisions` are validated AI readings of the CSV files (intake_data.py);
    author corrections always win, then AI decisions, then the filename rules."""
    authored = corrections
    ai_decisions: dict[str, Any] = {} if synthetic else (data_decisions or {})
    if synthetic:
        from menumotion_api.intake_metadata import confirmed_corrections

        corrections = confirmed_corrections(items, corrections)
    validate_corrections(items, corrections)
    issues: list[dict[str, Any]] = []
    files = []
    instructions = []
    assumptions: list[dict[str, str]] = []
    roles = {
        str(item["source_id"]): corrections.sources.get(
            str(item["source_id"]), SourceCorrection()
        ).role
        or inferred_role(item, item["report"])
        for item in items
    }
    manuscript = None
    if not synthetic and "manuscript" not in roles.values():
        instruction_text = "\n".join(
            text_of(item["report"])
            for item in items
            if roles[str(item["source_id"])] == "instructions"
        )
        instruction_text += "\n" + "\n".join(
            getattr(corrections, name) or "" for name in ("video", "lab", "page")
        )
        manuscript = manuscript_candidate(items, instruction_text)

    def assume(item: dict[str, Any], kind: str, value: str, reason: str, suffix: str) -> None:
        assumptions.append(
            {
                "field": f"sources/{item['source_id']}/{suffix}",
                "path": item["path"],
                "kind": kind,
                "value": value,
                "reason": reason,
            }
        )

    def issue(code: str, field: str, message: str, blocking: bool = True) -> None:
        issues.append({"code": code, "field": field, "message": message, "blocking": blocking})

    for item in items:
        identity = str(item["source_id"])
        change = corrections.sources.get(identity, SourceCorrection())
        report = item["report"]
        role = roles[identity]
        role_provenance = "user" if change.role else "local_rule"
        if not synthetic and change.role is None:
            reason = None
            if manuscript is not None and identity == manuscript[0]:
                role, reason = "manuscript", manuscript[1]
            elif report.get("kind") == "text" and any(
                token in PurePosixPath(item["path"]).stem.casefold()
                for token in ("voiceover", "narration", "script", "transcript")
            ):
                role, reason = "supporting_text", "looks like a narration script"
            if reason:
                role_provenance = "assumed"
                assume(item, "role", str(role), reason, "role")
        ai = ai_decisions.get(identity) or {}
        ai_units = {
            column: unit
            for column, unit in (ai.get("units") or {}).items()
            if column not in change.units
        }
        assumed_units = {} if synthetic else count_units(report, change.units)
        assumed_units = {**assumed_units, **ai_units}
        for column, unit in assumed_units.items():
            assume(
                item,
                "unit",
                unit,
                "read from the column name and values"
                if column in ai_units
                else "a count of items",
                f"units/{column}",
            )
        field = f"sources/{identity}"
        if role is None:
            issue(
                "ambiguous_role",
                field + "/role",
                "Choose this file’s role. A suggestion requires your explicit decision.",
            )
        if role == "instructions":
            instructions.append(text_of(report))
        files.append(
            {
                **{key: item[key] for key in ("source_id", "path", "sha256", "profile_id")},
                "kind": report.get("kind"),
                **({"figure_count": len(report["figures"])} if report.get("figures") else {}),
                "role": role,
                "role_provenance": role_provenance,
                "evidence_label": change.evidence_label,
                "columns": {
                    name: {
                        **stats,
                        **(
                            {
                                "unit": change.units[name],
                                "unit_source": "user"
                                if name in authored.sources.get(identity, SourceCorrection()).units
                                else "confirmed_fixture_metadata",
                            }
                            if name in change.units
                            else {"unit": assumed_units[name], "unit_source": "assumed"}
                            if name in assumed_units
                            else {}
                        ),
                    }
                    for name, stats in report.get("columns", {}).items()
                },
                "row_count": report.get("row_count"),
                "sample_rows": report.get("sample_rows", []),
                "pages": report.get("pages"),
                "transcript": change.transcript
                if change.transcript is not None
                else text_of(report)
                if report.get("kind") == "audio"
                else None,
                "transcript_reviewed": change.transcript_reviewed,
                "parser_issues": report.get("issues", []),
            }
        )
        if report.get("kind") == "audio" and (
            not change.transcript_reviewed or not files[-1]["transcript"].strip()
        ):
            issue(
                "transcript_review", field + "/transcript", "Review the transcript before planning."
            )
        for problem in report.get("issues", []):
            code = problem["code"]
            column = problem.get("column")
            if code in {"missing_unit", "unit_conflict"} and column in change.units:
                continue
            if code == "missing_unit" and column in assumed_units:
                continue
            target = (
                field + "/units/" + column
                if code in {"missing_unit", "unit_conflict"} and column
                else field + "/diagnostics"
            )
            issue(
                code,
                target,
                f"Parser reported {code.replace('_', ' ')}"
                + (f" for {column}." if column else "."),
                problem.get("confirmation_blocked", False),
            )

    sections = instruction_sections("\n\n".join(instructions))
    for name in ("video", "lab", "page"):
        typed = getattr(corrections, name)
        sections[name] = typed if typed is not None else sections.get(name, "")
    typed_any = any(getattr(corrections, name) for name in ("video", "lab", "page"))
    if corrections.outputs is not None:
        outputs = corrections.outputs.model_dump()
    else:
        # Without an explicit choice: the video is always wanted, the lab follows the
        # upload preference or a Lab section, and the page is ticked by default.
        outputs = {
            "video": True,
            "lab": bool(preferences.get("include_lab", True) or sections["lab"].strip()),
            "page": True,
        }
    if len(instructions) > 1:
        issue(
            "multiple_instructions",
            "instructions",
            "Choose one instructions file; more than one file looks like instructions.",
        )
    elif not instructions and not typed_any:
        issue(
            "missing_instructions",
            "instructions",
            "We couldn't find instructions in your upload. Tell us what to make below.",
        )
    if not any(outputs.values()):
        issue("no_outputs", "outputs", "Choose at least one thing to make.")
    has_voiceover = any(
        file["role"] == "voiceover" and file.get("kind") == "audio" for file in files
    )
    if outputs["video"] and corrections.narration and corrections.narration.mode == "uploaded":
        recordings = [item for item in items if roles[str(item["source_id"])] == "voiceover"]
        if not has_voiceover:
            issue("missing_voiceover", "narration", "Upload narration audio or choose an AI voice.")
        elif len(recordings) != 1:
            issue(
                "multiple_voiceovers", "narration", "Choose one narration recording or an AI voice."
            )
        elif recordings[0]["mime"] not in {"audio/wav", "audio/x-wav", "audio/wave"}:
            issue("voiceover_format", "narration", "Upload narration as WAV or choose an AI voice.")
    for name in ("video", "lab"):
        if outputs[name] and not sections[name].strip():
            issue("missing_instruction_section", name, f"Enter {name.title()} instructions.")
    # Only an explicit global CSV declaration can classify all datasets. Other prose is data.
    combined = "\n".join(instructions)
    model_csvs = bool(
        re.search(r"\b(?:all|supplied)\s+(?:synthetic/)?model[- ]output\s+CSVs\b", combined, re.I)
    )
    for file in files:
        identity = str(file["source_id"])
        field = f"sources/{identity}"
        if file["role"] in {"dataset", "figure"}:
            if file["evidence_label"] is None and file["role"] == "dataset" and model_csvs:
                file["evidence_label"] = "model_output"
                file["evidence_provenance"] = "explicit_instructions"
            elif file["evidence_label"] is not None:
                file["evidence_provenance"] = (
                    "user"
                    if authored.sources.get(identity, SourceCorrection()).evidence_label
                    else "confirmed_fixture_metadata"
                )
            ai = ai_decisions.get(identity) or {}
            if file["role"] == "dataset" and ai.get("figure"):
                # Untrusted AI reading; planning reports a scene that contradicts it.
                file["figure_hint"] = str(ai["figure"])[:80]
            if file["role"] == "dataset" and file["evidence_label"] is None and ai.get("split"):
                split = ai["split"]
                file["splits"] = [
                    {"label": group["label"], "column": split["column"], "values": group["values"]}
                    for group in split["groups"]
                ]
                file["evidence_provenance"] = "ai"
                assume(
                    file,
                    "split",
                    " + ".join(
                        f"{group['label']} ({', '.join(group['values'])})"
                        for group in split["groups"]
                    ),
                    ai["reason"],
                    "evidence_label",
                )
            elif file["role"] == "dataset" and file["evidence_label"] is None and ai.get("label"):
                file["evidence_label"] = ai["label"]
                file["evidence_provenance"] = "ai"
                assume(file, "evidence_label", ai["label"], ai["reason"], "evidence_label")
            if (
                not synthetic
                and file["role"] == "dataset"
                and file["evidence_label"] is None
                and not file.get("splits")
            ):
                label = dataset_label(file["path"])
                if label is not None:
                    file["evidence_label"] = label
                    file["evidence_provenance"] = "assumed"
                    assume(
                        file,
                        "evidence_label",
                        label,
                        "filename indicates recorded measurements"
                        if label == "recorded_data"
                        else "filename indicates model output",
                        "evidence_label",
                    )
            if file["evidence_label"] is None and not file.get("splits"):
                issue(
                    "missing_data_type",
                    field + "/evidence_label",
                    "Choose recorded data, model output or illustration.",
                )
            if synthetic and file["evidence_label"] == "recorded_data":
                issue(
                    "synthetic_evidence_conflict",
                    field + "/evidence_label",
                    "Synthetic fixture sources cannot be classified as recorded measurements.",
                )
    if not any(file["role"] == "manuscript" for file in files):
        issue("missing_manuscript", "sources", "Provide a manuscript PDF or assign its role.")
    video = {
        "audience": preferences.get("audience", "general"),
        "target_duration_s": preferences.get("duration_seconds", 120),
        "include_lab": outputs["lab"],
    }
    written_durations = total_duration_requests(sections["video"])
    if corrections.duration_s is not None:
        video["target_duration_s"] = corrections.duration_s
    elif "duration_seconds" not in preferences and written_durations:
        duration = written_durations[0]
        if MIN_VIDEO_SECONDS <= duration <= MAX_VIDEO_SECONDS:
            video["target_duration_s"] = duration
        else:
            issue(
                "invalid_duration",
                "video",
                f"Video duration must be between {MIN_VIDEO_SECONDS:g} and "
                f"{MAX_VIDEO_SECONDS:g} seconds.",
            )
    conflict = duration_conflict(sections["video"], video["target_duration_s"])
    if outputs["video"] and conflict:
        issue("duration_conflict", "video", conflict)
    figures = extracted_figures(items)
    return {
        "version": "intake-local-v1" if synthetic else VERSION,
        **(
            {"production_style": "detailed"}
            if preferences.get("production_style") == "detailed"
            else {}
        ),
        **preference_extras(preferences),
        "figures": [
            {**figure, "treatment": corrections.figures.get(figure["id"], "original")}
            for figure in figures
        ],
        **({"assumptions": assumptions} if not synthetic else {}),
        "files": files,
        "instructions": sections,
        "instructions_source": ("file" if instructions else "author" if typed_any else "missing"),
        "outputs": outputs,
        # A narrated video needs an audio voiceover; otherwise it is a silent animated video.
        "voiceover": has_voiceover,
        **({"narration": corrections.narration.model_dump()} if corrections.narration else {}),
        "video": video,
        "synthetic": synthetic,
        "issues": issues,
        "ready": not any(item["blocking"] for item in issues),
        "triage": "local_rules_only",
        "lab_mode": "data_explorer",
    }
