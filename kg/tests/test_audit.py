"""The fact audit (core/audit.py): a stratified sample of the stored facts, kept and exported for people to label."""

import csv
import io

import pytest

from core import audit, auth
from core import database as kgdb


def test_weights_fall_in_bands_by_their_lower_edge():
    bands = [audit.band(w) for w in (0.0, 0.35, 0.4999, 0.5, 0.55, 0.75, 0.9, 0.95, 0.975, 1.0)]
    assert bands == ["0.00-0.50", "0.00-0.50", "0.00-0.50", "0.50-0.70", "0.50-0.70", "0.70-0.85", "0.85-0.95",
                     "0.95-1.00", "0.95-1.00", "0.95-1.00"]
    assert audit.weight({"disbelief": 0.1}) == 0.9 and audit.weight({"disbelief": None}) == 0.0


def test_a_retired_fact_is_forgotten_and_a_replaced_one_superseded():
    assert audit.status({"invalid_at": None}) == "valid"
    assert audit.status({"invalid_at": "2026-11-01", "invalid_reason": "superseded by f_2"}) == "superseded"
    assert audit.status({"invalid_at": "2026-11-01", "invalid_reason": "forgotten: a single weak source"}) == "forgotten"
    assert audit.status({"invalid_at": "2026-11-01", "invalid_reason": None}) == "superseded"


def test_every_stratum_gets_one_first_and_the_rest_go_by_the_square_root_of_its_size():
    assert audit.allocate({"a": 400, "b": 100, "c": 1}, 31) == {"a": 20, "b": 10, "c": 1}
    assert audit.allocate({"a": 900, "b": 100}, 40) == {"a": 30, "b": 10}
    # More strata than the sample holds: the largest get one.
    assert audit.allocate({"a": 400, "b": 100, "c": 1}, 2) == {"a": 1, "b": 1, "c": 0}
    # Never more than a stratum holds; a sample larger than the graph takes it all.
    assert audit.allocate({"a": 3, "b": 2, "c": 0}, 50) == {"a": 3, "b": 2, "c": 0}


def _rows():
    rows = [{"uid": f"f_v{i:03d}", "relation": "supplies", "disbelief": 0.1, "invalid_at": None} for i in range(90)]
    rows += [{"uid": f"f_w{i:03d}", "relation": "supplies", "disbelief": 0.65, "invalid_at": None} for i in range(10)]
    rows += [{"uid": f"f_s{i:03d}", "relation": "has_state", "disbelief": 0.25, "invalid_at": "2026-11-02",
              "invalid_reason": "superseded"} for i in range(4)]
    rows += [{"uid": "f_x000", "relation": "has_state", "disbelief": 0.65, "invalid_at": "2026-11-03",
              "invalid_reason": "forgotten: a single weak source, not confirmed in 30 days"}]
    return rows


def test_a_sample_is_stratified_weighted_and_drawn_again_by_its_seed():
    drawn, table = audit.stratify(_rows(), 20, seed=7)
    assert len(drawn) == 20
    assert table == [
        {"relation": "has_state", "band": "0.00-0.50", "status": "forgotten", "facts": 1, "sampled": 1},
        {"relation": "has_state", "band": "0.70-0.85", "status": "superseded", "facts": 4, "sampled": 3},
        {"relation": "supplies", "band": "0.00-0.50", "status": "valid", "facts": 10, "sampled": 4},
        {"relation": "supplies", "band": "0.85-0.95", "status": "valid", "facts": 90, "sampled": 12},
    ]
    assert drawn["f_x000"] == {"relation": "has_state", "band": "0.00-0.50", "status": "forgotten", "represents": 1.0}
    strong = [d for u, d in drawn.items() if u.startswith("f_v")]
    assert len(strong) == 12 and {d["represents"] for d in strong} == {7.5}
    # Weighted, the sample stands for the whole graph.
    assert round(sum(d["represents"] for d in drawn.values())) == len(_rows())
    assert audit.stratify(_rows(), 20, seed=7)[0] == drawn
    assert audit.stratify(list(reversed(_rows())), 20, seed=7)[0] == drawn    # the graph's order doesn't matter
    assert audit.stratify(_rows(), 20, seed=8)[0].keys() != drawn.keys()


class _DB:
    def __init__(self, rows):
        self.rows, self.exists_ = rows, bool(rows)

    async def exists(self, domain):
        return self.exists_

    async def cypher(self, domain, query, **params):
        assert "MATCH (:Entity)-[r:Fact]->(:Entity)" in query
        return self.rows


def _stub(monkeypatch, saved):
    async def get_facts(db, domain, uids):
        out = []
        for r in db.rows:
            if r["uid"] in uids and r["uid"] != "f_v001":          # one was deleted meanwhile
                out.append({"uid": r["uid"], "relation": r["relation"], "fact": f"Fact {r['uid']}",
                            "source_name": "A", "target_name": "B", "weight": audit.weight(r), "evidence": 7,
                            "sources": [f"ep_{i}" for i in range(7)], "created_at": "2026-10-01",
                            "invalid_at": r.get("invalid_at"), "invalid_reason": r.get("invalid_reason")})
        return out

    async def get_episodes(db, domain, uids):
        assert len(uids) == audit.SOURCES_SHOWN                     # only the pages that are listed
        return [{"uid": u, "source": f"https://example.org/{u}", "title": u, "content_status": "full"}
                for u in uids if u != "ep_2"]                        # a page that is gone is left out

    async def insert_doc(db, domain, type_, doc, json_fields=()):
        assert type_ == "FactAudit" and json_fields == audit.AUDIT_JSON
        saved.append(doc)
        return {"created_at": "2026-12-09T08:00:00+00:00", **doc}
    monkeypatch.setattr(kgdb, "get_facts", get_facts)
    monkeypatch.setattr(kgdb, "get_episodes", get_episodes)
    monkeypatch.setattr(kgdb, "insert_doc", insert_doc)


async def test_a_drawn_sample_is_kept_with_the_pages_each_fact_rests_on(monkeypatch):
    saved = []
    _stub(monkeypatch, saved)
    rows = [r for r in _rows() if r["uid"] in ("f_v000", "f_v001", "f_w000", "f_x000")]
    a = await audit.draw(_DB(rows), "d", size=10, seed=3)
    assert saved and saved[0]["uid"].startswith("audit_")
    assert (a["seed"], a["size"], a["population"], a["sampled"]) == (3, 10, 4, 3)
    assert [i["uid"] for i in a["items"]] == ["f_x000", "f_w000", "f_v000"]       # status, band, relation, uid
    first = a["items"][0]
    assert (first["status"], first["band"], first["represents"], first["evidence"]) == ("forgotten", "0.00-0.50", 1.0, 7)
    assert [p["uid"] for p in first["sources"]] == ["ep_0", "ep_1", "ep_3", "ep_4"]
    assert sum(s["facts"] for s in a["strata"]) == 4 and a["bands"] == list(audit.BANDS)
    # f_v001 was deleted after the scan: its stratum's one fact left stands for both.
    strong = next(s for s in a["strata"] if s["band"] == "0.85-0.95")
    assert (strong["facts"], strong["sampled"]) == (2, 1)
    assert next(i for i in a["items"] if i["uid"] == "f_v000")["represents"] == 2.0


async def test_a_domain_without_facts_has_nothing_to_audit(monkeypatch):
    _stub(monkeypatch, [])
    with pytest.raises(audit.AuditError):
        await audit.draw(_DB([]), "d")


def test_the_export_has_a_row_per_fact_with_its_pages_and_no_formula_a_spreadsheet_would_run():
    item = {"uid": "f_1", "relation": "supplies", "status": "valid", "band": "0.85-0.95", "weight": 0.9,
            "evidence": 2, "represents": 7.5, "source_name": "=HYPERLINK(\"http://x\")", "fact": "-1 is a number",
            "target_name": " =1+1", "invalid_reason": None,
            "sources": [{"source": "https://example.org/a"}, {"source": "https://example.org/b"}]}
    rows = list(csv.reader(io.StringIO(audit.to_csv({"items": [item]}))))
    assert rows[0] == list(audit.CSV_COLUMNS)
    row = dict(zip(rows[0], rows[1]))
    assert row["source_name"] == "'=HYPERLINK(\"http://x\")" and row["fact"] == "'-1 is a number"
    assert row["target_name"] == "' =1+1"
    assert row["pages"] == "https://example.org/a https://example.org/b"
    assert (row["weight"], row["invalid_reason"], row["label"], row["note"]) == ("0.9", "", "", "")


def test_drawing_a_sample_takes_an_editor_and_reading_it_a_viewer():
    assert auth.needed("POST", "/domains/d/audit") == ("d", "editor")
    assert auth.needed("GET", "/domains/d/audit") == ("d", "viewer")


def _kept(monkeypatch, items):
    """An audit kept in memory; get_doc yields before answering, as a database call would."""
    import asyncio
    import copy
    import json
    kept = {"audit_1": {"uid": "audit_1", "items": items}}

    async def get_doc(db, domain, type_, uid, json_fields=()):
        assert type_ == "FactAudit" and json_fields == audit.AUDIT_JSON
        await asyncio.sleep(0)
        return copy.deepcopy(kept.get(uid))

    async def update_doc(db, domain, type_, uid, changes, json_fields=()):
        await asyncio.sleep(0)
        kept[uid] = {**kept[uid], **json.loads(json.dumps(changes))}
        return True
    monkeypatch.setattr(kgdb, "get_doc", get_doc)
    monkeypatch.setattr(kgdb, "update_doc", update_doc)
    return kept


async def test_a_label_goes_on_the_fact_in_its_audit_with_who_and_when_and_clears(monkeypatch):
    kept = _kept(monkeypatch, [{"uid": "f_1", "fact": "A supplies B"}, {"uid": "f_2", "fact": "B uses C"}])
    item = await audit.label(None, "d", "audit_1", "f_1", "wrong", "  the page says the reverse  ", by="u_1")
    assert (item["label"], item["note"], item["labeled_by"]) == ("wrong", "the page says the reverse", "u_1")
    assert kept["audit_1"]["items"][0] == item and "label" not in kept["audit_1"]["items"][1]
    row = dict(zip(audit.CSV_COLUMNS, list(csv.reader(io.StringIO(audit.to_csv(kept["audit_1"]))))[1]))
    assert (row["label"], row["note"]) == ("wrong", "the page says the reverse")
    cleared = await audit.label(None, "d", "audit_1", "f_1", None)
    assert not {"label", "note", "labeled_by", "labeled_at"} & cleared.keys()
    assert kept["audit_1"]["items"][0] == {"uid": "f_1", "fact": "A supplies B"}


async def test_labels_written_at_once_are_both_kept(monkeypatch):
    import asyncio
    kept = _kept(monkeypatch, [{"uid": "f_1"}, {"uid": "f_2"}])
    await asyncio.gather(audit.label(None, "d", "audit_1", "f_1", "correct"),
                         audit.label(None, "d", "audit_1", "f_2", "unsure"))
    assert [i.get("label") for i in kept["audit_1"]["items"]] == ["correct", "unsure"]


async def test_a_label_needs_a_known_value_audit_and_fact(monkeypatch):
    _kept(monkeypatch, [{"uid": "f_1"}])
    with pytest.raises(audit.AuditError):
        await audit.label(None, "d", "audit_1", "f_1", "maybe")
    with pytest.raises(LookupError):
        await audit.label(None, "d", "audit_9", "f_1", "correct")
    with pytest.raises(LookupError):
        await audit.label(None, "d", "audit_1", "f_9", "correct")


async def test_a_page_is_served_whole_with_its_tier():
    class DB:
        async def cypher(self, domain, query, **params):
            assert "ep.content AS content" in query and params == {"uid": "ep_1"}
            return [{"uid": "ep_1", "source": "https://arxiv.org/abs/1", "content": "Whole text."}]
    page = await kgdb.episode_page(DB(), "d", "ep_1")
    assert page["content"] == "Whole text." and page["tier"]


def test_labeling_takes_an_editor_and_reading_a_page_a_viewer():
    assert auth.needed("PUT", "/domains/d/audit/audit_1/facts/f_1") == ("d", "editor")
    assert auth.needed("GET", "/domains/d/episodes/ep_1") == ("d", "viewer")
