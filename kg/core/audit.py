"""The fact audit: how many of the stored facts are right, band by band (docs/roadmap.md, Phase I · I4). No one knows
yet; the exam measures answers, not what the graph holds.

    sample   a stratified sample of the domain's facts. A stratum is a relation type, a weight band and a status: valid,
             superseded, or forgotten (retired by learning.forget). Every stratum with facts gets one first (the largest
             first when there are more strata than the sample holds); the rest go by the square root of each one's
             size, between an equal share (what a band's precision needs) and a proportional one (what the whole
             graph's needs). Within a stratum the facts are drawn at random. The seed is kept: the same seed on the
             same graph draws the same sample
    weight   each sampled fact `represents` its stratum's facts over the ones drawn from it, so precision over a band
             or the whole graph is the labels weighted by it, not their plain share
    kept     each sample is a FactAudit document: every stratum (sampled or not) with its size, and each drawn fact
             with the pages it rests on. A new sample never replaces an older one, and labels go on the facts
    label    a person marks a drawn fact correct, wrong or unsure, with a note, after reading the pages it rests on
             (GET /domains/{d}/episodes/{uid}); the label goes on the fact in its audit, with who and when, and is
             cleared with null. One audit's labels are written one at a time, so two at once don't lose either
    export   JSON, or CSV for a spreadsheet: one row per fact, its pages' addresses, its label and note (empty when
             not labeled yet)

Forgotten facts whose entities were deleted with them (learning.forget) are gone, so they cannot be drawn.
"""

import asyncio
import csv
import io
import math
import random
from collections import Counter

from core import database as kgdb
from core.database import ArcadeDB
from core.learning import FORGOTTEN

SIZE = 200          # facts drawn by default: what one person labels in a sitting or two
# Weight bands. One source alone is trusted at one of the Validator's steps (0.35 rumor, 0.55 analysis, 0.75 reputable
# reporting, 0.9 primary), or less where its tier caps it (core/sources.py): each step has a band of its own, and above
# 0.95 takes more than one source. Below 0.5 is what forgetting retires.
BANDS = (0.5, 0.7, 0.85, 0.95)
SOURCES_SHOWN = 5   # pages listed per fact (its first sources); `evidence` says how many there are
AUDIT_JSON = ("bands", "strata", "items")
LABELS = ("correct", "wrong", "unsure")
NOTE_MAX = 1000
CSV_COLUMNS = ("uid", "relation", "status", "band", "weight", "evidence", "represents", "source_name", "fact",
               "target_name", "invalid_reason", "pages", "label", "note")


class AuditError(ValueError):
    pass


def band(weight: float) -> str:
    """The band a weight falls in, e.g. "0.70-0.85" (its lower edge included)."""
    edges = (0.0, *BANDS, 1.0)
    i = sum(weight >= edge for edge in BANDS)
    return f"{edges[i]:.2f}-{edges[i + 1]:.2f}"


def status(row: dict) -> str:
    if row.get("invalid_at") is None:
        return "valid"
    return "forgotten" if (row.get("invalid_reason") or "").startswith(FORGOTTEN) else "superseded"


def weight(row: dict) -> float:
    """1 - disbelief, rounded as the API shows it (database._fact)."""
    disbelief = row.get("disbelief")
    return round(1.0 - (1.0 if disbelief is None else disbelief), 4)


def allocate(sizes: dict, n: int) -> dict:
    """How many to draw from each stratum: n split by the square root of the sizes (Huntington-Hill's divisors, so
    every stratum gets one before any gets two; the largest first when n is short), never more than a stratum holds."""
    out = {k: 0 for k in sizes}

    def priority(k):
        root = math.sqrt(sizes[k])
        return (math.inf if out[k] == 0 else root / math.sqrt(out[k] * (out[k] + 1)), sizes[k])

    for _ in range(min(n, sum(sizes.values()))):
        out[max((k for k in sizes if out[k] < sizes[k]), key=priority)] += 1
    return out


def stratify(rows: list[dict], n: int, seed: int) -> tuple[dict[str, dict], list[dict]]:
    """Draw n of these fact rows: {uid: {relation, band, status, represents}} and the table of every stratum."""
    strata: dict[tuple, list[str]] = {}
    for r in rows:
        strata.setdefault((r["relation"], band(weight(r)), status(r)), []).append(r["uid"])
    sizes = {k: len(strata[k]) for k in sorted(strata)}
    take = allocate(sizes, n)
    rng = random.Random(seed)
    drawn = {}
    for k, size in sizes.items():
        for uid in rng.sample(sorted(strata[k]), take[k]):
            drawn[uid] = {"relation": k[0], "band": k[1], "status": k[2], "represents": round(size / take[k], 4)}
    table = [{"relation": k[0], "band": k[1], "status": k[2], "facts": size, "sampled": take[k]}
             for k, size in sizes.items()]
    return drawn, table


def _key(d: dict) -> tuple:
    return d["relation"], d["band"], d["status"]


async def _rows(db: ArcadeDB, domain: str) -> list[dict]:
    """Every fact, with what its stratum needs."""
    if not await db.exists(domain):
        return []
    return await db.cypher(domain, "MATCH (:Entity)-[r:Fact]->(:Entity) RETURN r.uid AS uid, type(r) AS relation, "
                                   "r.disbelief AS disbelief, r.invalid_at AS invalid_at, r.invalid_reason AS invalid_reason")


async def draw(db: ArcadeDB, domain: str, size: int = SIZE, seed: int | None = None) -> dict:
    """A new stratified sample of the domain's facts, kept as a FactAudit document and returned."""
    rows = await _rows(db, domain)
    if not rows:
        raise AuditError("This domain has no facts to audit yet")
    seed = random.SystemRandom().randrange(2**31) if seed is None else seed
    drawn, table = stratify(rows, size, seed)
    facts = await kgdb.get_facts(db, domain, list(drawn))
    pages = {p["uid"]: p for p in await kgdb.get_episodes(
        db, domain, sorted({s for f in facts for s in (f.get("sources") or [])[:SOURCES_SHOWN]}))}
    # A fact gone since the scan (forget deletes entities with their edges): its stratum stands on the ones left.
    kept = Counter(_key(drawn[f["uid"]]) for f in facts)
    sizes = {_key(row): row["facts"] for row in table}
    for row in table:
        row["sampled"] = kept[_key(row)]
    for d in drawn.values():
        if kept[_key(d)]:
            d["represents"] = round(sizes[_key(d)] / kept[_key(d)], 4)
    items = []
    for f in sorted(facts, key=lambda f: (drawn[f["uid"]]["status"], drawn[f["uid"]]["band"], f["relation"], f["uid"])):
        items.append({
            "uid": f["uid"], "fact": f.get("fact"), "source_name": f.get("source_name"),
            "target_name": f.get("target_name"), **drawn[f["uid"]], "weight": f["weight"],
            "evidence": f.get("evidence"), "created_at": f.get("created_at"), "invalid_at": f.get("invalid_at"),
            "invalid_reason": f.get("invalid_reason"),
            "sources": [pages[s] for s in (f.get("sources") or [])[:SOURCES_SHOWN] if s in pages],
        })
    doc = {"uid": kgdb.new_uid("audit"), "seed": seed, "size": size, "population": len(rows), "sampled": len(items),
           "bands": list(BANDS), "strata": table, "items": items}
    return await kgdb.insert_doc(db, domain, "FactAudit", doc, AUDIT_JSON)


async def latest(db: ArcadeDB, domain: str) -> dict | None:
    rows = await kgdb.find_docs(db, domain, "FactAudit", AUDIT_JSON, limit=1)
    return rows[0] if rows else None


_writing: dict[tuple[str, str], asyncio.Lock] = {}


async def label(db: ArcadeDB, domain: str, audit_uid: str, fact_uid: str, value: str | None, note: str = "",
                by: str = "") -> dict:
    """Label one of an audit's facts (correct, wrong, unsure; None clears it) and return the fact as now kept. The
    audit is read and written whole, under a lock per audit: of two labels at once, both are kept."""
    if value is not None and value not in LABELS:
        raise AuditError(f"A label is one of {', '.join(LABELS)}")
    async with _writing.setdefault((domain, audit_uid), asyncio.Lock()):
        found = await kgdb.get_doc(db, domain, "FactAudit", audit_uid, AUDIT_JSON)
        if not found:
            raise LookupError("No such fact audit")
        item = next((i for i in found.get("items") or [] if i.get("uid") == fact_uid), None)
        if item is None:
            raise LookupError("This fact is not in the audit")
        for k in ("label", "note", "labeled_by", "labeled_at"):
            item.pop(k, None)
        if value is not None:
            item.update(label=value, note=note.strip()[:NOTE_MAX], labeled_by=by, labeled_at=kgdb.now())
        if not await kgdb.update_doc(db, domain, "FactAudit", audit_uid, {"items": found["items"]}, AUDIT_JSON):
            raise LookupError("No such fact audit")
    return item


def _cell(value) -> str | float | int:
    """A CSV cell. Text that a spreadsheet would run as a formula (a page's sentence may start with "=") is quoted."""
    if value is None:
        return ""
    if isinstance(value, str) and (value[:1] in ("\t", "\r") or value.lstrip()[:1] in ("=", "+", "-", "@")):
        return "'" + value
    return value


def to_csv(audit: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(CSV_COLUMNS)
    for item in audit.get("items") or []:
        row = {**item, "pages": " ".join(p.get("source") or "" for p in item.get("sources") or [])}
        w.writerow([_cell(row.get(c)) for c in CSV_COLUMNS])
    return out.getvalue()
