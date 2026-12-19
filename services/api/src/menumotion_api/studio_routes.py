"""Canonical Studio destinations emitted by API responses."""

from urllib.parse import quote, urlencode
from uuid import UUID


def storyboard_url(project_id: UUID | str, scene_id: str | None = None) -> str:
    path = f"/projects/{quote(str(project_id), safe='')}/storyboard"
    return path + ("?" + urlencode({"scene": scene_id}) if scene_id else "")
