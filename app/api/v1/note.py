from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Request

from app.api.cache import cached_proxy_get, invalidate_cache
from app.api.proxy import proxy_delete, proxy_get, proxy_patch, proxy_post
from app.auth import admin_required, superadmin_required
from app.schemas import (
    NamedCreate,
    NoteCreate,
    NoteDetailed,
    NoteFilters,
    NoteResponse,
    TagCreate,
)

router = APIRouter(prefix="/notes", tags=["notes"])


@router.get("/filters", response_model=NoteFilters)
async def note_filters(request: Request):
    """Get all filter options for notes."""
    return await cached_proxy_get(request.app.state.db_client, request.app.state.filter_cache, "notes/filters")


@router.get("/")
async def list_notes(
    request: Request,
    search: Optional[str] = None,
    note_type_ids: Optional[str] = None,
    temporality_ids: Optional[str] = None,
    diary_ids: Optional[str] = None,
    author_ids: Optional[str] = None,
    tag_ids: Optional[str] = None,
    organization_ids: Optional[str] = None,
    city_name_ids: Optional[str] = None,
    geo_name_ids: Optional[str] = None,
    point_ids: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
):
    """List notes with optional filtering. Multi-value filters take comma-separated ids."""
    params: dict = {"extended": "true"}
    if search:
        params["search"] = search
    for key, value in (
        ("note_type_ids", note_type_ids),
        ("temporality_ids", temporality_ids),
        ("diary_ids", diary_ids),
        ("author_ids", author_ids),
        ("tag_ids", tag_ids),
        ("organization_ids", organization_ids),
        ("city_name_ids", city_name_ids),
        ("geo_name_ids", geo_name_ids),
        ("point_ids", point_ids),
    ):
        if value:
            params[key] = value
    if date_from:
        params["date_from"] = date_from.isoformat()
    if date_to:
        params["date_to"] = date_to.isoformat()
    return await proxy_get(request.app.state.db_client, "notes/", params=params)


@router.post("/tags", status_code=201, dependencies=[Depends(admin_required)])
async def create_tag(body: TagCreate, request: Request):
    """Create a new tag."""
    result = await proxy_post(
        request.app.state.db_client,
        "notes/tags/",
        body.model_dump(mode="json"),
    )
    # Сбрасываем кэш фильтров, чтобы новый тег сразу появился в списке.
    invalidate_cache(request.app.state.filter_cache, "notes/filters")
    return result


@router.delete("/tags/{tag_id}", status_code=204, dependencies=[Depends(superadmin_required)])
async def delete_tag(tag_id: int, request: Request):
    """Delete a tag. Blocked (409) if it is still used by notes. Superadmin only."""
    await proxy_delete(request.app.state.db_client, f"notes/tags/{tag_id}")
    # Сбрасываем кэш фильтров, чтобы удалённый тег сразу исчез из списка.
    invalidate_cache(request.app.state.filter_cache, "notes/filters")


# Новые тегоподобные справочники свидетельства — create/delete полностью
# аналогичны тегам (с тем же сбросом кэша фильтров). Регистрируем циклом,
# чтобы не дублировать код. Удаление блокируется (409), если значение
# используется хотя бы одним свидетельством (проверка в database-core).
_NOTE_TAXONOMY_PREFIXES = ("organizations", "city-names", "geo-names", "personalities")


def _register_note_taxonomy(prefix: str) -> None:
    @router.post(
        f"/{prefix}",
        status_code=201,
        name=f"create_{prefix}",
        dependencies=[Depends(admin_required)],
    )
    async def create_item(body: NamedCreate, request: Request):
        result = await proxy_post(
            request.app.state.db_client,
            f"notes/{prefix}/",
            body.model_dump(mode="json"),
        )
        invalidate_cache(request.app.state.filter_cache, "notes/filters")
        return result

    @router.delete(
        f"/{prefix}/{{item_id}}",
        status_code=204,
        name=f"delete_{prefix}",
        dependencies=[Depends(superadmin_required)],
    )
    async def delete_item(item_id: int, request: Request):
        await proxy_delete(request.app.state.db_client, f"notes/{prefix}/{item_id}")
        invalidate_cache(request.app.state.filter_cache, "notes/filters")


for _prefix in _NOTE_TAXONOMY_PREFIXES:
    _register_note_taxonomy(_prefix)


@router.get("/detailed/{note_id}", response_model=NoteDetailed)
async def detailed_note(note_id: int, request: Request):
    """Get note with full author and point details."""
    return await proxy_get(request.app.state.db_client, f"notes/detailed/{note_id}")


@router.get("/by-point/{point_id}")
async def notes_by_point(point_id: int, request: Request):
    """List full notes for a specific point."""
    return await proxy_get(
        request.app.state.db_client,
        f"points/{point_id}/notes",
        params={"extended": "true"},
    )


@router.get("/{note_id}/edit")
async def get_note_for_edit(note_id: int, request: Request):
    """Get a note in the exact shape needed to prefill the edit form
    (author_id, tag_ids, note_to_points with descriptions/coords)."""
    return await proxy_get(request.app.state.db_client, f"notes/{note_id}/edit")


@router.get("/{note_id}", response_model=NoteResponse)
async def get_note(note_id: int, request: Request):
    """Get full note details with relations."""
    return await proxy_get(
        request.app.state.db_client,
        f"notes/{note_id}",
        params={"extended": "true"},
    )


@router.post("/", response_model=NoteResponse, status_code=201, dependencies=[Depends(admin_required)])
async def create_note(body: NoteCreate, request: Request):
    """Create a new note."""
    return await proxy_post(
        request.app.state.db_client,
        "notes/",
        body.model_dump(mode="json"),
    )


@router.patch("/{note_id}", dependencies=[Depends(superadmin_required)])
async def update_note(note_id: int, body: NoteCreate, request: Request):
    """Update an existing note. Superadmin only."""
    return await proxy_patch(
        request.app.state.db_client,
        f"notes/{note_id}",
        body.model_dump(mode="json"),
    )


@router.delete("/{note_id}", status_code=204, dependencies=[Depends(superadmin_required)])
async def delete_note(note_id: int, request: Request):
    """Delete a note and its tag/point links. Superadmin only."""
    await proxy_delete(request.app.state.db_client, f"notes/{note_id}")
