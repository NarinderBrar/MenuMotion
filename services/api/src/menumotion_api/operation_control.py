"""Durable owner cancellation, backed by the existing project event stream."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any
from uuid import UUID

from menumotion_api.projects import ProjectConflict, ProjectStore

_scope: ContextVar[tuple[UUID, int] | None] = ContextVar("operation_scope", default=None)


class OperationCancelled(ProjectConflict):
    pass


def control(conn: Any, project_id: UUID) -> dict[str, Any]:
    row = conn.execute(
        "SELECT sequence,payload FROM project_events WHERE project_id=%s "
        "AND event_type='operation.control' ORDER BY sequence DESC LIMIT 1",
        (project_id,),
    ).fetchone()
    return row["payload"] if row else {"cancelled": False, "generation": 0}


def check_operation(conn: Any, project_id: UUID, generation: int | None = None) -> int:
    state = control(conn, project_id)
    scoped = _scope.get()
    expected = (
        generation
        if generation is not None
        else (scoped[1] if scoped and scoped[0] == project_id else None)
    )
    current = int(state.get("generation", 0))
    if state["cancelled"] or (expected is not None and expected != current):
        raise OperationCancelled("Operation cancelled. Resume when you are ready.")
    return current


@contextmanager
def operation_scope(store: ProjectStore, project_id: UUID) -> Iterator[None]:
    with store.connection() as conn:
        generation = check_operation(conn, project_id)
    token = _scope.set((project_id, generation))
    try:
        yield
    finally:
        _scope.reset(token)
