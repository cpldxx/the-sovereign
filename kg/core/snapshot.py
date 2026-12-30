"""The graph as it stood at a past date, rebuilt from the dates the graph itself keeps — so past states can sit the
exam's current pool (docs/roadmap.md, Phase I · I5: a learning curve).

    history   every fact and entity with its embedding, and every episode's date, read once (load)
    at        what was there at a date: the facts created by then and not yet superseded or forgotten; the entities
              created by then
    query     the facts Graph RAG would have found for a question: the same ranking as today's (kg.ranked), searched
              in memory and exactly — the vector indexes hold today's graph, whose later facts would take the places

It is a reconstruction. What the graph doesn't keep can't come back, and mostly makes a past state look poorer than it
was: an entity deleted since is gone with its facts, a merged one is its survivor, and a fact counts as valid from its
creation if a later source revived it after it had been superseded. A fact's strength then is an estimate: the
reliability of each source isn't stored, so the sources it had by the date get an equal share each of its strength
today. Compare past states with each other and with the present rebuilt the same way, not with an ordinary sitting."""

import asyncio
import math
from array import array
from datetime import datetime, timezone

from core import database as kgdb
from core import kg
from core.database import ArcadeDB, moment


def _unit(v: array | list[float] | None) -> array | None:
    """A vector at length 1, compact like the rows' own (database.every_row)."""
    norm = math.sqrt(math.sumprod(v, v)) if v else 0.0
    return array("f", (x / norm for x in v)) if norm else None


def _nearest(rows: list[dict], vector: list[float], k: int) -> list[dict]:
    """The k rows closest to a vector by their `unit` embeddings, each with its `similarity`; those without one never
    match."""
    q = _unit(vector)
    if not q:
        return []
    near = [(math.sumprod(r["unit"], q), r) for r in rows if r["unit"]]
    near.sort(key=lambda x: -x[0])
    return [{**_plain(r), "similarity": round(s, 4)} for s, r in near[:k]]


def _plain(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "unit"}


def _then(fact: dict, when: datetime, read_at: dict[str, datetime]) -> dict:
    """A fact as it was at a date: the sources read by then (its first always counts: it made the fact), and its
    strength with them alone, each taken to be as reliable as the others."""
    sources = fact.get("sources") or []
    had = [s for n, s in enumerate(sources) if n == 0 or (s in read_at and read_at[s] <= when)]
    disbelief = fact.get("disbelief")
    if disbelief is not None and len(had) < len(sources):
        disbelief = disbelief ** (len(had) / len(sources))
    return {**{k: v for k, v in fact.items() if k != "updated_at"}, "sources": had,
            "evidence": min(len(had), fact.get("evidence") or 0), "disbelief": disbelief, "invalid_at": None,
            "invalid_reason": None}


class Snapshot:
    """The graph at one date (History.at)."""

    def __init__(self, facts: list[dict], entities: list[dict]):
        self.facts = facts          # as API facts (database._fact), strongest first, each with its `unit` embedding
        self.entities = entities

    async def search_entities(self, vector: list[float], k: int) -> list[dict]:
        return await asyncio.to_thread(_nearest, self.entities, vector, k)

    async def search_facts(self, vector: list[float], k: int) -> list[dict]:
        return await asyncio.to_thread(_nearest, self.facts, vector, k)

    async def expand(self, entity_uids: list[str], limit: int) -> list[dict]:
        """The facts touching these entities, strongest first, each with its `embedding`."""
        near = set(entity_uids)
        found = [f for f in self.facts if f["source_uid"] in near or f["target_uid"] in near][:limit]
        return [{**_plain(f), "embedding": f["unit"]} for f in found]

    async def query(self, vectors: list[list[float]], k: int = 5) -> list[dict]:
        """The facts found for a question, by what it is searched by (kg.search_vectors): closest first."""
        return (await kg.ranked(vectors, k, self.search_entities, self.search_facts, self.expand))[1]


class History:
    """Everything the graph holds, with its dates (load). Large: keep it for one run, not longer."""

    def __init__(self, facts: list[dict], entities: list[dict], episodes: list[dict]):
        """Rows as stored; facts and entities with their `embedding`, episodes as {uid, created_at}."""
        self._facts = [(moment(f.get("created_at")), moment(f.get("invalid_at")),
                        {**{k: v for k, v in f.items() if k != "embedding"}, "unit": _unit(f.get("embedding"))})
                       for f in facts]
        self._entities = [(moment(e.get("created_at")), {"uid": e["uid"], "name": e.get("name"),
                                                          "unit": _unit(e.get("embedding"))}) for e in entities]
        self._read_at = {e["uid"]: t for e in episodes if (t := moment(e.get("created_at")))}

    def dates(self, points: int) -> list[datetime]:
        """`points` dates evenly apart from the graph's first fact, itself left out, to now, the last. None for a graph
        without a dated fact."""
        made = [t for t, _, _ in self._facts if t]
        if not made:
            return []
        first, last = min(made), datetime.now(timezone.utc)
        return [first + (last - first) * n / points for n in range(1, points)] + [last]

    def at(self, when: datetime) -> Snapshot:
        """The graph as it stood at `when` (an aware datetime). What has no creation date was there from the start."""
        facts = [_then(f, when, self._read_at) for made, ended, f in self._facts
                 if (made is None or made <= when) and (ended is None or ended > when)]
        facts.sort(key=lambda f: 1.0 if f.get("disbelief") is None else f["disbelief"])
        return Snapshot([kgdb._fact(f) for f in facts],
                        [e for made, e in self._entities if made is None or made <= when])


async def load(db: ArcadeDB, domain: str) -> History:
    """The domain's whole history, read once. Built in a thread: every embedding is normalized, seconds on a large graph."""
    rows = [await kgdb.every_row(db, domain, kind) for kind in ("fact", "entity", "episode")]
    return await asyncio.to_thread(History, *rows)
