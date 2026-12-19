"""Previously owner-confirmed synthetic metadata, bound to exact path AND bytes."""

import json
from importlib.resources import files
from typing import Any

from menumotion_api.intake_rules import Corrections, SourceCorrection


def confirmed_corrections(items: list[dict[str, Any]], author: Corrections) -> Corrections:
    record = json.loads(files("menumotion_api").joinpath("intake_confirmations.json").read_text())
    if record.get("confirmed") is not True or record.get("scope") != "synthetic_T0_intake":
        raise ValueError("Invalid synthetic metadata record")
    sources = dict(author.sources)
    for item in items:
        entry = record["sources"].get(item["path"])
        if entry is None or entry["sha256"] != item["sha256"]:
            continue
        identity = str(item["source_id"])
        base = entry["correction"]
        change = author.sources.get(identity, SourceCorrection()).model_dump(exclude_unset=True)
        sources[identity] = SourceCorrection.model_validate(
            {**base, **change, "units": {**base.get("units", {}), **change.get("units", {})}}
        )
    return author.model_copy(update={"sources": sources})
