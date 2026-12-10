"""Entity and episode routes — what the graph knows about one thing, and where it came from."""

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from core import database as kgdb
from core import exam, kg
from domains.registry import load_domain

router = APIRouter(prefix="/domains", tags=["entities"])


def _require(domain: str) -> None:
    try:
        load_domain(domain)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{domain_name}/entities/{uid}")
async def get_entity(domain_name: str, uid: str, req: Request):
    """The entity, every fact touching it (strongest first, superseded included), and the episodes mentioning it."""
    _require(domain_name)
    detail = await kgdb.entity_detail(req.app.state.db, domain_name, uid)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Entity {uid} not found")
    return detail


@router.get("/{domain_name}/episodes")
async def list_episodes(domain_name: str, req: Request, limit: int = Query(50, ge=1, le=500)):
    """Ingested sources, newest first."""
    _require(domain_name)
    return {"episodes": await kgdb.list_episodes(req.app.state.db, domain_name, limit)}


@router.get("/{domain_name}/episodes/{uid}")
async def get_episode(domain_name: str, uid: str, req: Request):
    """One source page as the graph read it: address, title, tier and its whole text."""
    _require(domain_name)
    page = await kgdb.episode_page(req.app.state.db, domain_name, uid)
    if not page:
        raise HTTPException(status_code=404, detail=f"Episode {uid} not found")
    return page


@router.get("/{domain_name}/facts")
async def api_facts(domain_name: str, req: Request, uids: str = ""):
    """Facts by uid (comma-separated, at most 200) — e.g. the facts a report or an answer rests on."""
    _require(domain_name)
    wanted = [u for u in uids.split(",") if u][:200]
    return {"facts": await kgdb.get_facts(req.app.state.db, domain_name, wanted)}


class SourcesRequest(BaseModel):
    urls: list[str] = Field(default_factory=list, max_length=500)
    held_only: bool = False


@router.post("/{domain_name}/sources")
async def known_sources(domain_name: str, request: SourcesRequest, req: Request):
    """Which of these URLs research should skip: those the graph has already read in full, and the exam's sources —
    held out, so the graph learns the exam's answers elsewhere (core/exam.py). A failed read is not known.
    held_only: the exam's sources alone — a one-shot report starts from nothing, so the graph's pages are fair game."""
    _require(domain_name)
    db = req.app.state.db
    held = await exam.held_out(db, domain_name)
    read = set() if request.held_only else set(await kg.known_sources(db, domain_name, request.urls))
    return {"known": [u for u in dict.fromkeys(request.urls) if u in read or u in held]}


class PageRequest(BaseModel):
    url: str
    text: str = ""


@router.post("/{domain_name}/held-out")
async def held_copy(domain_name: str, request: PageRequest, req: Request):
    """Whether research may show its agent a page it read: {held_out: the exam or practice source the page is, or is a
    copy of, else null}. For runs that ingest nothing (one-shot reports); an ingest refuses such a page itself."""
    _require(domain_name)
    return {"held_out": await exam.held_copy(req.app.state.db, domain_name, request.url, request.text)}
