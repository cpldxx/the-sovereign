"""The fact audit (core/audit.py): a stratified sample of the stored facts for people to label, exported."""

import re
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from core import audit, auth

router = APIRouter(tags=["audit"])


class Draw(BaseModel):
    size: int = Field(default=audit.SIZE, ge=10, le=1000)   # facts to draw
    seed: int | None = Field(default=None, ge=0)            # the same seed on the same graph draws the same sample


@router.post("/domains/{domain_name}/audit")
async def api_draw(domain_name: str, req: Request, body: Draw | None = None):
    """Draw a new sample of the domain's facts, stratified by relation type, weight band and status, and keep it."""
    auth.require(domain_name, "editor")
    body = body or Draw()
    try:
        return await audit.draw(req.app.state.db, domain_name, body.size, body.seed)
    except audit.AuditError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/domains/{domain_name}/audit")
async def api_audit(domain_name: str, req: Request, format: Literal["json", "csv"] = "json"):
    """The latest sample ({audit}; null before the first), or with format=csv one row per fact to label."""
    auth.require(domain_name)
    found = await audit.latest(req.app.state.db, domain_name)
    if format == "json":
        return {"audit": found}
    if not found:
        raise HTTPException(status_code=404, detail="No fact audit yet")
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{domain_name}-fact-audit-{(found.get('created_at') or '')[:10]}.csv")
    return PlainTextResponse(audit.to_csv(found), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})
