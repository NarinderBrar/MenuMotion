"""Local publishing (plan 5.4, local slice).

An approved candidate becomes an immutable, numbered release whose public manifest lists
only public material: the video, its captions and the research page text. The private
source record, approvals and composition report never enter it (5.3.7). Releases are
served at /r/<slug> (current) and /r/<slug>/v/<n>; only files named in the release
manifest can be fetched. Synthetic fixtures can never be published (5.4.6). Public
hosting on its own domain is deployment work (5.4.3/5.4.5, needs 0.7).
"""

import hashlib
import html
import json
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, Response
from psycopg.types.json import Jsonb

from menumotion_api.final_review import latest_candidate
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore, ProjectStoreDep
from menumotion_api.revisions import revision

router = APIRouter(tags=["Publish"])
PUBLIC_FILES = {"video.mp4": "video/mp4", "captions.vtt": "text/vtt"}
MAX_FILE = 512 * 1024 * 1024


def slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:56].strip("-")
    return slug or "project"


def unique_slug(conn: Any, project_id: UUID, title: str) -> str:
    row = conn.execute("SELECT slug FROM projects WHERE id=%s", (project_id,)).fetchone()
    if row and row["slug"]:
        return str(row["slug"])
    base, number = slugify(title), 1
    slug = base
    while conn.execute(
        "SELECT 1 FROM projects WHERE slug=%s AND id<>%s", (slug, project_id)
    ).fetchone():
        number += 1
        slug = f"{base}-{number}"
    conn.execute("UPDATE projects SET slug=%s WHERE id=%s", (slug, project_id))
    return slug


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def public_manifest(
    conn: Any, project_id: UUID, candidate: dict[str, Any], slug: str, version: int
) -> dict[str, Any]:
    document = revision(conn, project_id, candidate["revision"])["document"]
    outputs = candidate["manifest"].get("composition", {})
    files = {}
    for name in PUBLIC_FILES:
        output = outputs.get(name)
        if output:
            files[name] = {"artifact_id": str(output["id"]), "sha256": output["sha256"]}
    if "video.mp4" not in files:
        raise ProjectConflict("The approved candidate has no video")
    page = document["page"]
    labels = sorted({scene["evidence_label"] for scene in document["storyboard"]["scenes"]})
    return {
        "schema": "menumotion-public-release-v1",
        "slug": slug,
        "version": version,
        "title": page["title"],
        "authors": [author.get("name", "") for author in page.get("authors", [])],
        "sections": [
            {"title": section["title"], "text": section.get("text", "")}
            for section in page.get("sections", [])
            if section.get("kind") in {"abstract", "text"} and section.get("text")
        ],
        "evidence_labels": labels,
        "files": files,
        "candidate_hash": candidate["content_hash"],
        "published_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def approved(conn: Any, project_id: UUID, candidate: dict[str, Any]) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM approvals WHERE project_id=%s AND scope='final' "
            "AND invalidated_at IS NULL AND target_hash=%s",
            (project_id, candidate["content_hash"]),
        ).fetchone()
    )


def releases(conn: Any, project_id: UUID) -> dict[str, Any]:
    slug = conn.execute("SELECT slug FROM projects WHERE id=%s", (project_id,)).fetchone()
    rows = conn.execute(
        "SELECT version,status,is_current,created_at,manifest FROM publication_releases "
        "WHERE project_id=%s ORDER BY version DESC",
        (project_id,),
    ).fetchall()
    base = f"/r/{slug['slug']}" if slug and slug["slug"] else None
    return {
        "url": base if any(row["is_current"] for row in rows) else None,
        "releases": [
            {
                "version": row["version"],
                "status": row["status"],
                "current": row["is_current"],
                "created_at": row["created_at"].isoformat(),
                "url": f"{base}/v/{row['version']}" if base else None,
                "candidate_hash": row["manifest"].get("candidate_hash"),
            }
            for row in rows
        ],
    }


@router.get("/v1/projects/{project_id}/releases")
def read_releases(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        return releases(conn, project_id)


@router.post("/v1/projects/{project_id}/publish")
def publish(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as raw:
        conn: Any = raw
        project = store.lock_project(conn, project_id, profile.user_id)
        if project.is_fixture:
            raise ProjectConflict("Synthetic test projects can never be published")
        if project.status != "final_review":
            raise ProjectConflict("Publish needs an approved finished video")
        candidate = latest_candidate(conn, project_id)
        if not approved(conn, project_id, candidate):
            raise ProjectConflict("Approve the final version before publishing")
        existing = conn.execute(
            "SELECT version FROM publication_releases WHERE project_id=%s AND status='live' "
            "AND manifest->>'candidate_hash'=%s",
            (project_id, candidate["content_hash"]),
        ).fetchone()
        if existing:  # duplicate publish of the same approved video: just make it current
            switch(conn, project_id, existing["version"])
            return releases(conn, project_id)
        document = revision(conn, project_id, candidate["revision"])["document"]
        slug = unique_slug(conn, project_id, document["page"]["title"])
        version = conn.execute(
            "SELECT coalesce(max(version),0)+1 AS n FROM publication_releases WHERE project_id=%s",
            (project_id,),
        ).fetchone()["n"]
        manifest = public_manifest(conn, project_id, candidate, slug, version)
        conn.execute(
            "INSERT INTO publication_releases (id,project_id,candidate_id,version,status,"
            "manifest,manifest_hash) VALUES (%s,%s,%s,%s,'building',%s,%s)",
            (
                uuid4(),
                project_id,
                candidate["id"],
                version,
                Jsonb(manifest),
                "sha256:" + hashlib.sha256(canonical(manifest)).hexdigest(),
            ),
        )
        conn.execute(
            "UPDATE publication_releases SET status='ready' WHERE project_id=%s AND version=%s",
            (project_id, version),
        )
        switch(conn, project_id, version)
        return releases(conn, project_id)


def switch(conn: Any, project_id: UUID, version: int) -> None:
    """Atomic pointer swap within the caller's transaction."""
    conn.execute(
        "UPDATE publication_releases SET is_current=false WHERE project_id=%s AND is_current",
        (project_id,),
    )
    row = conn.execute(
        "UPDATE publication_releases SET is_current=true,status='live' "
        "WHERE project_id=%s AND version=%s "
        "AND status IN ('ready','live','unpublished') RETURNING 1",
        (project_id, version),
    ).fetchone()
    if row is None:
        raise ProjectNotFound("Release not found")


@router.post("/v1/projects/{project_id}/releases/{version}/current")
def make_current(
    project_id: UUID, version: int, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        switch(conn, project_id, version)
        return releases(conn, project_id)


@router.post("/v1/projects/{project_id}/unpublish")
def unpublish(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        conn.execute(
            "UPDATE publication_releases SET is_current=false,status='unpublished' "
            "WHERE project_id=%s AND status='live'",
            (project_id,),
        )
        return releases(conn, project_id)


def public_release(conn: Any, slug: str, version: int | None) -> dict[str, Any]:
    query = (
        "SELECT r.manifest FROM publication_releases r JOIN projects p ON p.id=r.project_id "
        "WHERE p.slug=%s AND NOT p.is_fixture AND p.status<>'deleting' AND r.status='live' AND "
    )
    row = (
        conn.execute(query + "r.is_current", (slug,)).fetchone()
        if version is None
        else conn.execute(query + "r.version=%s", (slug, version)).fetchone()
    )
    if row is None:
        raise ProjectNotFound("Nothing is published here")
    return dict(row["manifest"])


SECURITY = {
    "Content-Security-Policy": "default-src 'none'; media-src 'self'; style-src 'unsafe-inline'; "
    "img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def render(manifest: dict[str, Any], base: str) -> str:
    e = html.escape
    sections = "".join(
        f"<section><h2>{e(s['title'])}</h2><p>{e(s['text'])}</p></section>"
        for s in manifest["sections"]
    )
    captions = (
        f'<track kind="captions" src="{e(base)}/captions.vtt" srclang="en" label="English" default>'
        if "captions.vtt" in manifest["files"]
        else ""
    )
    labels = ", ".join(
        {"recorded_data": "recorded data", "model_output": "model output"}.get(
            x, x.replace("_", " ")
        )
        for x in manifest["evidence_labels"]
    )
    authors = e(", ".join(a for a in manifest["authors"] if a))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(manifest["title"])}</title>
<style>
body{{margin:0;font-family:system-ui,sans-serif;color:#161616;background:#f2f3f5}}
main{{max-width:56rem;margin:0 auto;padding:1.5rem 1rem 4rem}}
h1{{font-size:1.9rem;line-height:1.2}}
video{{width:100%;border-radius:12px;background:#000}}
section{{background:#fff;border:1px solid #d9dbe0;border-radius:12px;
padding:1rem 1.25rem;margin-top:1rem}}
.meta{{color:#5d5d5d;font-size:.9rem}}
</style>
</head><body><main><p class="meta">MenuMotion · version {int(manifest["version"])}</p>
<h1>{e(manifest["title"])}</h1>{f'<p class="meta">{authors}</p>' if authors else ""}
<video controls preload="metadata" src="{e(base)}/video.mp4">{captions}</video>
<p class="meta">Labels in this video: {e(labels)}. Recorded data comes from the authors'
measurements; model output from calculation; illustrations explain ideas.</p>
{sections}</main></body></html>"""


def read_object(store: ProjectStore, artifact_id: str, sha256: str) -> bytes:
    with store.connection() as raw:
        conn: Any = raw
        row = conn.execute(
            "SELECT object_key,size_bytes,sha256 FROM artifacts WHERE id=%s", (UUID(artifact_id),)
        ).fetchone()
    if row is None or row["sha256"] != sha256 or row["size_bytes"] > MAX_FILE:
        raise ProjectNotFound("File not available")
    response = store.store.get_object(store.settings.s3_bucket, row["object_key"])
    try:
        return bytes(response.read())
    finally:
        response.close()
        response.release_conn()


def page(store: ProjectStore, slug: str, version: int | None) -> HTMLResponse:
    with store.connection() as conn:
        manifest = public_release(conn, slug, version)
    base = f"/r/{slug}" + (f"/v/{version}" if version is not None else "")
    return HTMLResponse(render(manifest, base), headers=SECURITY)


def file(store: ProjectStore, slug: str, version: int | None, name: str) -> Response:
    if name not in PUBLIC_FILES:
        raise ProjectNotFound("File not available")
    with store.connection() as conn:
        manifest = public_release(conn, slug, version)
    entry = manifest["files"].get(name)
    if entry is None:
        raise ProjectNotFound("File not available")
    raw = read_object(store, entry["artifact_id"], entry["sha256"])
    return Response(raw, media_type=PUBLIC_FILES[name], headers=SECURITY)


@router.get("/r/{slug}", response_class=HTMLResponse)
def current_page(slug: str, store: ProjectStoreDep) -> HTMLResponse:
    return page(store, slug, None)


@router.get("/r/{slug}/v/{version}", response_class=HTMLResponse)
def version_page(slug: str, version: int, store: ProjectStoreDep) -> HTMLResponse:
    return page(store, slug, version)


@router.get("/r/{slug}/{name}")
def current_file(slug: str, name: str, store: ProjectStoreDep) -> Response:
    return file(store, slug, None, name)


@router.get("/r/{slug}/v/{version}/{name}")
def version_file(slug: str, version: int, name: str, store: ProjectStoreDep) -> Response:
    return file(store, slug, version, name)
