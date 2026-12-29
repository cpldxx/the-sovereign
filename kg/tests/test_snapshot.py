"""The graph as it stood at a past date (core/snapshot.py): what was there, what it was worth, what a question finds."""

from datetime import datetime, timezone

import pytest

from core import database as kgdb
from core import kg, snapshot


def day(n: int) -> datetime:
    return datetime(2026, 11, n, 12, tzinfo=timezone.utc)


def fact(uid, made, a="e_a", b="e_b", ended=None, vec=(1.0, 0.0), sources=("ep1",), disbelief=0.4):
    return {"uid": uid, "fact": uid, "relation": "affects", "source_uid": a, "target_uid": b, "created_at": made,
            "invalid_at": ended, "invalid_reason": "superseded" if ended else None, "sources": list(sources),
            "updated_at": "2026-11-20T00:00:00+00:00", "evidence": len(sources), "disbelief": disbelief,
            "embedding": list(vec) if vec else None}


def entity(uid, made, vec=(0.0, 1.0)):
    return {"uid": uid, "name": uid, "created_at": made, "embedding": list(vec)}


EPISODES = [{"uid": f"ep{n}", "created_at": f"2026-11-{n:02d}T00:00:00+00:00"} for n in (1, 5, 9)]


def uids(rows):
    return [r["uid"] for r in rows]


def test_a_past_date_has_what_was_created_by_then_and_not_yet_superseded():
    h = snapshot.History([fact("f_old", "2026-11-01T00:00:00+00:00", ended="2026-11-06T00:00:00+00:00"),
                          fact("f_new", "2026-11-06T00:00:00+00:00"),
                          fact("f_undated", None)],
                         [entity("e_a", "2026-11-01T00:00:00+00:00"), entity("e_b", "2026-11-06T00:00:00+00:00")],
                         EPISODES)
    then, later = h.at(day(3)), h.at(day(8))
    assert sorted(uids(then.facts)) == ["f_old", "f_undated"] and uids(then.entities) == ["e_a"]
    old = next(f for f in then.facts if f["uid"] == "f_old")
    assert old["valid"] and old["invalid_at"] is None and old["invalid_reason"] is None   # nobody knew yet
    assert "updated_at" not in old
    assert sorted(uids(later.facts)) == ["f_new", "f_undated"] and uids(later.entities) == ["e_a", "e_b"]


def test_a_fact_is_as_strong_as_the_sources_it_had_by_then():
    """Three sources of 0.5: disbelief 0.125 today, 0.25 with two, 0.5 with the first alone."""
    h = snapshot.History([fact("f", "2026-11-01T00:00:00+00:00", sources=("ep1", "ep5", "ep9"), disbelief=0.125)],
                         [], EPISODES)
    seen = [(f["weight"], f["evidence"], f["sources"]) for f in (h.at(day(n)).facts[0] for n in (2, 6, 10))]
    assert seen == [(0.5, 1, ["ep1"]), (0.75, 2, ["ep1", "ep5"]), (0.875, 3, ["ep1", "ep5", "ep9"])]


def test_the_first_source_counts_even_when_its_page_is_gone():
    h = snapshot.History([fact("f", "2026-11-01T00:00:00+00:00", sources=("ep_gone", "ep9"), disbelief=0.25)],
                         [], EPISODES)
    assert h.at(day(2)).facts[0]["sources"] == ["ep_gone"] and h.at(day(2)).facts[0]["weight"] == 0.5


async def test_a_later_fact_never_takes_a_past_ones_place():
    """The closest facts today came later: at a past date the question finds what was closest then."""
    later = [fact(f"f_later{n}", "2026-11-09T00:00:00+00:00") for n in range(20)]
    h = snapshot.History([*later, fact("f_then", "2026-11-01T00:00:00+00:00", vec=(0.8, 0.6))], [], EPISODES)
    found = await h.at(day(3)).query([[2.0, 0.0]], k=3)
    assert [(f["uid"], f["similarity"]) for f in found] == [("f_then", 0.8)]
    assert "unit" not in found[0] and "embedding" not in found[0]
    assert "f_then" not in uids((await h.at(day(10)).search_facts([1.0, 0.0], 3)))


async def test_a_question_finds_the_same_facts_as_graph_rag(monkeypatch):
    """The present, rebuilt, ranks as kg._query does over the same rows: hits, then those around, closest first."""
    rows = [fact("f_hit", "2026-11-01T00:00:00+00:00", "e_a", "e_b", vec=(1.0, 0.0)),
            fact("f_hub", "2026-11-01T00:00:00+00:00", "e_a", "e_c", vec=(0.0, 1.0), disbelief=0.01),
            fact("f_near", "2026-11-01T00:00:00+00:00", "e_d", "e_a", vec=(0.8, 0.6)),
            fact("f_bare", "2026-11-01T00:00:00+00:00", "e_a", "e_e", vec=None),
            fact("f_far", "2026-11-01T00:00:00+00:00", "e_x", "e_y", vec=(0.6, 0.8))]
    now = snapshot.History(rows, [], EPISODES).at(day(10))
    found = await now.query([[1.0, 0.0]], k=1)
    assert uids(found) == ["f_hit", "f_near", "f_hub", "f_bare"]

    async def vectors(db, domain, question):
        return [[1.0, 0.0]]

    async def none(*a, **k):
        return []

    async def search_facts(db, domain, vector, k):
        return [{**rows[0], "similarity": 1.0}]

    async def expand(db, domain, seeds, limit=40, embeddings=False):
        return [dict(r) for r in rows[1:4]]
    monkeypatch.setattr(kg, "search_vectors", vectors)
    for fn, stand_in in (("search_entities", none), ("search_facts", search_facts), ("expand", expand),
                         ("get_entities", none), ("get_episodes", none)):
        monkeypatch.setattr(kgdb, fn, stand_in)
    out = await kg._query(None, "d", "q", 1, {})
    assert [(f["uid"], f["similarity"]) for f in out["facts"]] == [(f["uid"], f["similarity"]) for f in found]


async def test_the_whole_history_is_read_page_by_page():
    """One answer holds only so many rows: a graph larger than a page comes whole, each row once."""
    asked = []

    class DB:
        async def cypher(self, domain, query, after, n):
            asked.append(after)
            return [fact(f"f{i}", None) for i in range(5) if f"f{i}" > after][:n]
    rows = await kgdb.every_row(DB(), "d", "fact", page=2)
    assert uids(rows) == ["f0", "f1", "f2", "f3", "f4"] and rows[0]["embedding"].itemsize == 4   # compact
    assert asked == ["", "f1", "f3"]


@pytest.mark.db
async def test_the_stored_graph_as_it_stood(scratch):
    db, d = scratch
    for uid in ("e_a", "e_b"):
        await kgdb.create_entity(db, d, {"uid": uid, "name": uid, "type": "entity", "keys": [uid],
                                         "created_at": "2026-11-01T00:00:00+00:00"}, [0.0, 1.0, 0.0])
    old = await kgdb.create_fact(db, d, "e_a", "affects", "e_b", "old", [1.0, 0.0, 0.0], "ep1", 0.5)
    new = await kgdb.create_fact(db, d, "e_a", "affects", "e_b", "new", [1.0, 0.1, 0.0], "ep5", 0.5)
    for uid, made, ended in ((old, "2026-11-01", "2026-11-06"), (new, "2026-11-06", None)):
        await db.cypher(d, "MATCH ()-[r:Fact]->() WHERE r.uid = $u SET r.created_at = $m, r.invalid_at = $e", u=uid,
                        m=f"{made}T00:00:00+00:00", e=ended and f"{ended}T00:00:00+00:00")
    h = await snapshot.load(db, d)
    assert uids(await h.at(day(3)).query([[1.0, 0.0, 0.0]])) == [old]
    assert uids(await h.at(day(8)).query([[1.0, 0.0, 0.0]])) == [new]
