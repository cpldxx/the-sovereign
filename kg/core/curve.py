"""The learning curve: the graph as it stood at past dates sits the exam's current set (docs/roadmap.md, Phase I · I5).

The score's own history can't tell it: a new version of the exam starts a new series. Here one set is sat by every past
state of the graph (core/snapshot.py), the last of them the present rebuilt the same way, all by the same models on the
same day, every answer and grade written anew (exam.in_a_row). The set's sources were new to the graph when it was set,
so no past state had read them either.

The graph is read once, at the start: what research stores meanwhile is in none of the points. The latest curve is the
Setting document "exam_curve", its sittings ExamRun documents marked `curve` (and `as_of`, the date of the graph), out
of the graph's series. Read it with snapshot's limits: a past state may look poorer than it was."""

import asyncio
import time
from collections.abc import AsyncIterator

from core import exam, kg, snapshot
from core.database import ArcadeDB, now

CURVE = "exam_curve"   # Setting key
POINTS = 5             # dates, unless asked for more

_drawing: set[str] = set()   # domains whose past graphs are sitting


class Past(exam.Graph):
    """The graph as it stood at a date, shown to the examiner as today's is (exam.Graph)."""

    def __init__(self, then: snapshot.Snapshot):
        self.then = then

    async def context(self, db: ArcadeDB, domain: str, q: dict) -> list[dict]:
        return (await self.then.query(await kg.search_vectors(db, domain, q["question"]), 8))[:exam.FACTS_SHOWN]

    async def size(self, db: ArcadeDB, domain: str) -> dict:
        return {"entities": len(self.then.entities), "facts": len(self.then.facts)}


def drawing(domain: str) -> bool:
    return domain in _drawing


async def draw(db: ArcadeDB, domain: str, kind: str = "exam", points: int = POINTS) -> dict:
    """The graph as it stood at `points` dates — evenly apart from its first fact to now, the last — sits the set
    (`kind`), then the curve (latest). The domain is held throughout. Busy while a sitting runs."""
    _enough(points)
    exam._claim(domain, _drawing)
    try:
        return await _draw(db, domain, kind, points)
    finally:
        exam._release(domain, _drawing)


def start(db: ArcadeDB, domain: str, kind: str = "exam", points: int = POINTS) -> bool:
    """draw in the background (an hour or more with a local model). False if a sitting of the domain is running."""
    _enough(points)

    async def work() -> str:
        c = await _draw(db, domain, kind, points)
        return f"{kind} curve: " + ", ".join(f"{s['as_of'][:10]} {s['score']}" for s in c["sittings"])
    return exam._in_background(domain, _drawing, work, f"{kind} curve")


def _enough(points: int) -> None:
    if points < 2:
        raise exam.ExamError("A curve needs two dates at least")


async def _draw(db: ArcadeDB, domain: str, kind: str, points: int) -> dict:
    record = {"kind": kind, "curve": str(time.time_ns()), "points": points, "started_at": now(), "finished_at": None,
              "stopped": ""}

    async def past() -> AsyncIterator[tuple[exam.Answerer, dict]]:
        history = await snapshot.load(db, domain)
        dates = history.dates(points)
        if not dates:
            raise exam.ExamError("The graph holds no fact yet")
        for when in dates:
            yield Past(await asyncio.to_thread(history.at, when)), {"curve": record["curve"],
                                                                    "as_of": when.isoformat(timespec="seconds")}
    await exam.in_a_row(db, domain, CURVE, record, past())
    return await latest(db, domain)


async def latest(db: ArcadeDB, domain: str) -> dict | None:
    """The latest curve, None before the first: {kind, curve, points, started_at, finished_at, stopped, running,
    interrupted, version, grader, answer_model, grader_model, sittings: [{as_of, score, score_range, answered, partial,
    open, conflicts, total, graph: its size then, seconds}] oldest state first, gain: the last state's lead over the
    first {lead, lead_range}, paired on the questions graded at both (None with fewer than two), noise_floor: what a
    score of this set moves by with nothing learned (exam.floor; None unless a resit measured it)}."""
    found = await exam.sat_in_a_row(db, domain, CURVE, "curve", _drawing)
    if not found:
        return None
    c, runs = found
    gain = None
    if len(runs) > 1:
        first = {x["id"]: x["points"] for x in runs[0]["items"] if x["evidence"]}
        gain = exam._lead([(exam._page(x), x["points"], first[x["id"]]) for x in runs[-1]["items"]
                           if x["evidence"] and x["id"] in first])
    return {**c, "sittings": [{"as_of": r["as_of"], **s} for r, s in zip(runs, c["sittings"], strict=True)],
            "gain": gain, "noise_floor": exam.floor(await exam.noise(db, domain), runs[0] if runs else None, c["kind"])}


def markdown(c: dict | None) -> str:
    """A curve as Markdown: what `./sovereign curve` prints."""
    if not c:
        return "No curve yet: ./sovereign curve <domain> has the graph as it stood at past dates sit the exam.\n"
    out = [f"## The {c['kind']}, sat by the graph as it stood at past dates (started {c['started_at'][:16]})", ""]
    if c["running"]:
        out += ["Still running: these have sat so far.", ""]
    if c["interrupted"]:
        out += ["Interrupted (the KG stopped during it): these sat before it did.", ""]
    if c["stopped"]:
        out += [f"Stopped early, at {c['stopped']}", ""]
    if c["version"] is not None:
        out += [f"Version {c['version']} of the set, the same for every date. Each past graph is rebuilt from the "
                "dates its facts keep; the last is the present, rebuilt the same way.", ""]
    out += exam._by(c)
    out += ["| The graph as of (UTC) | Entities | Facts | Score | 95 % range | Answered | Partial | Open |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
    out += [f"| {s['as_of'][:16].replace('T', ' ')} | {s['graph']['entities']:,} | {s['graph']['facts']:,} | "
            f"{s['score']} | {exam._span(s['score_range'])} | {s['answered']} | {s['partial']} | {s['open']} |"
            for s in c["sittings"]]
    if (g := c["gain"]) and g["lead"] is not None:
        out += ["", f"From the first date to the last: {g['lead']:+d} points on the same questions, 95 % range "
                    f"{exam._span(g['lead_range'], signed=True)}. A range that spans 0 is no measured gain."]
    if f := c["noise_floor"]:
        out += ["", f"With nothing learned this set's score moved by {f['spread']} points over {f['sittings']} "
                    "sittings (the latest resit): a step no larger than that tells nothing."]
    return "\n".join(out) + "\n"
