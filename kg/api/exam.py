"""The exam (core/exam.py): how much of the research charter the graph can answer — the score over time, each core
question's state, and every question's answer from the graph alone. And the practice set: the same, from other
sources — what research is steered by and changes are tried on, so the exam stays a measure."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from core import auth, curve, exam

router = APIRouter(tags=["exam"])


class Sit(BaseModel):
    wait: bool = False   # take it now and return the result (minutes with a local model); otherwise in the background
    fresh: bool = False  # new questions from the same charter first (the score starts a new series)
    kind: Literal["exam", "practice"] = "exam"


@router.get("/domains/{domain_name}/exam")
async def api_exam(domain_name: str, req: Request):
    """The exam (its questions, version), the latest sitting with every answer, the history of scores (oldest first),
    each with its change since the sitting before and whether that is within the exam's own noise (`noise_floor`: what
    the latest sitting's score moves by with nothing learned, from the latest resit; null before one), whether a
    sitting (`running`) or a resit (`resitting`) is running — and the practice set, the same way."""
    auth.require(domain_name)
    db = req.app.state.db
    latest = await exam.latest(db, domain_name)
    floor = exam.floor(await exam.noise(db, domain_name), latest)
    return {"exam": await exam.current(db, domain_name), "latest": latest,
            "history": exam.read_against(await exam.history(db, domain_name), floor), "noise_floor": floor,
            "running": exam.running(domain_name), "resitting": exam.resitting(domain_name),
            "practice": {"set": await exam.current(db, domain_name, "practice"),
                         "latest": await exam.latest(db, domain_name, "practice"),
                         "history": await exam.history(db, domain_name, kind="practice")}}


@router.post("/domains/{domain_name}/exam")
async def api_sit(domain_name: str, req: Request, body: Sit | None = None):
    """Take the exam (or the practice set: `kind`): set (again) from the charter if it changed, every question answered
    from the graph alone. A domain without a charter is skipped — {skipped: why}."""
    auth.require(domain_name, "editor")
    db = req.app.state.db
    if not (await exam.charter.get(db, domain_name))["charter"]:
        return {"skipped": "no research charter yet"}
    body = body or Sit()
    if body.wait:
        try:
            return await exam.take(db, domain_name, body.fresh, body.kind)
        except exam.Busy as e:
            raise HTTPException(status_code=409, detail=str(e))
        except exam.ExamError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"The exam failed: {type(e).__name__}: {e}")
    if not exam.start(db, domain_name, body.fresh, (body.kind,)):
        return {"busy": True}
    return JSONResponse({"started": True}, status_code=202)


class Compare(BaseModel):
    wait: bool = False   # sit now and return the comparison (an hour or more with a local model); else in the background
    kind: Literal["exam", "practice"] = "exam"


@router.post("/domains/{domain_name}/exam/compare")
async def api_compare(domain_name: str, req: Request, body: Compare | None = None):
    """Every answerer sits the exam (or the practice set) at one sitting — the graph and each baseline, one after the
    other on the same version — and their comparison is kept (GET). A domain without a charter is skipped."""
    auth.require(domain_name, "editor")
    db = req.app.state.db
    if not (await exam.charter.get(db, domain_name))["charter"]:
        return {"skipped": "no research charter yet"}
    body = body or Compare()
    if body.wait:
        try:
            return await exam.sit_all(db, domain_name, body.kind)
        except exam.Busy as e:
            raise HTTPException(status_code=409, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"The comparison failed: {type(e).__name__}: {e}")
    if not exam.start_all(db, domain_name, body.kind):
        return {"busy": True}
    return JSONResponse({"started": True}, status_code=202)


@router.get("/domains/{domain_name}/exam/compare")
async def api_comparison(domain_name: str, req: Request, format: Literal["json", "markdown"] = "json"):
    """The latest comparison of every answerer at one sitting ({running, comparison}; null before the first) — or, with
    format=markdown, the tables `./sovereign compare` prints."""
    auth.require(domain_name)
    found = await exam.comparison(req.app.state.db, domain_name)
    if format == "markdown":
        return PlainTextResponse(exam.markdown(found))
    return {"running": exam.comparing(domain_name), "comparison": found}


class Resit(BaseModel):
    wait: bool = False   # sit now and return the spread (an hour or more with a local model); else in the background
    kind: Literal["exam", "practice"] = "exam"
    times: int = Field(exam.RESITS, ge=2, le=5)   # sittings in a row


@router.post("/domains/{domain_name}/exam/resit")
async def api_resit(domain_name: str, req: Request, body: Resit | None = None):
    """The graph sits the exam (or the practice set) `times` times in a row, every answer and grade written anew — how
    far the score moves with nothing learned (GET). Kept out of the graph's scores. A domain without a charter is
    skipped."""
    auth.require(domain_name, "editor")
    db = req.app.state.db
    if not (await exam.charter.get(db, domain_name))["charter"]:
        return {"skipped": "no research charter yet"}
    body = body or Resit()
    if body.wait:
        try:
            return await exam.resit(db, domain_name, body.kind, body.times)
        except exam.Busy as e:
            raise HTTPException(status_code=409, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"The resit failed: {type(e).__name__}: {e}")
    if not exam.start_resit(db, domain_name, body.kind, body.times):
        return {"busy": True}
    return JSONResponse({"started": True}, status_code=202)


@router.get("/domains/{domain_name}/exam/resit")
async def api_noise(domain_name: str, req: Request, format: Literal["json", "markdown"] = "json"):
    """The latest resit ({running, resit}; null before the first): each sitting's score and how far they lie apart —
    or, with format=markdown, what `./sovereign resit` prints."""
    auth.require(domain_name)
    found = await exam.noise(req.app.state.db, domain_name)
    if format == "markdown":
        return PlainTextResponse(exam.noise_markdown(found))
    return {"running": exam.resitting(domain_name), "resit": found}


class Curve(BaseModel):
    wait: bool = False   # sit now and return the curve (an hour or more with a local model); else in the background
    kind: Literal["exam", "practice"] = "exam"
    points: int = Field(curve.POINTS, ge=2, le=8)   # dates, the present the last


@router.post("/domains/{domain_name}/exam/curve")
async def api_draw_curve(domain_name: str, req: Request, body: Curve | None = None):
    """The graph as it stood at `points` dates, evenly apart from its first fact to now, sits the exam (or the practice
    set) as it is, every answer and grade written anew (GET). Kept out of the graph's scores. A domain without a
    charter is skipped."""
    auth.require(domain_name, "editor")
    db = req.app.state.db
    if not (await exam.charter.get(db, domain_name))["charter"]:
        return {"skipped": "no research charter yet"}
    body = body or Curve()
    if body.wait:
        try:
            return await curve.draw(db, domain_name, body.kind, body.points)
        except exam.Busy as e:
            raise HTTPException(status_code=409, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"The curve failed: {type(e).__name__}: {e}")
    if not curve.start(db, domain_name, body.kind, body.points):
        return {"busy": True}
    return JSONResponse({"started": True}, status_code=202)


@router.get("/domains/{domain_name}/exam/curve")
async def api_curve(domain_name: str, req: Request, format: Literal["json", "markdown"] = "json"):
    """The latest learning curve ({running, curve}; null before the first): the score of the graph as it stood at each
    date, on one set — or, with format=markdown, what `./sovereign curve` prints."""
    auth.require(domain_name)
    found = await curve.latest(req.app.state.db, domain_name)
    if format == "markdown":
        return PlainTextResponse(curve.markdown(found))
    return {"running": curve.drawing(domain_name), "curve": found}


@router.get("/domains/{domain_name}/exam/versions")
async def api_versions(domain_name: str, req: Request, kind: Literal["exam", "practice"] = "exam"):
    """Every version of the exam (or the practice set: `kind`), oldest first, the current one last: when each was set
    and replaced, how many questions and sources it has."""
    auth.require(domain_name)
    return {"versions": await exam.versions(req.app.state.db, domain_name, kind)}


@router.get("/domains/{domain_name}/exam/versions/{number}")
async def api_version(domain_name: str, number: int, req: Request, kind: Literal["exam", "practice"] = "exam"):
    """One version as it was set: its questions, reference answers and sources, with `replaced_at`."""
    auth.require(domain_name)
    found = await exam.version(req.app.state.db, domain_name, number, kind)
    if not found:
        raise HTTPException(status_code=404, detail=f"No version {number} of the {kind} was kept")
    return found


@router.delete("/domains/{domain_name}/exam/questions/{qid}")
async def api_remove(domain_name: str, qid: str, req: Request, kind: Literal["exam", "practice"] = "exam"):
    """Drop a question that is off the mark: a new version of the exam without it (the score starts a new series)."""
    auth.require(domain_name, "editor")
    try:
        return await exam.remove(req.app.state.db, domain_name, qid, kind)
    except exam.ExamError as e:
        raise HTTPException(status_code=422, detail=str(e))
