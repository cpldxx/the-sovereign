"""The daily report (core/digest.py): a domain that stopped learning says so in its briefing. No database, no model,
no research service: stand-ins."""

from core import digest

PAGES = {"kind": "pages", "since": "2026-10-16T12:00:00+00:00", "hours": 96,
         "message": "No new page read for 4 days (last: 2026-10-16)"}
EXAM = {"kind": "exam", "since": "2026-10-15T04:00:00+00:00", "hours": 128,
        "message": "The exam was last sat 5 days ago (2026-10-15)"}
_LISTS = ("episodes", "entities", "facts_created", "facts_strengthened", "facts_invalidated", "reviews_opened",
          "reviews_decided")


def _stand_ins(monkeypatch, stalls, changes=None) -> dict:
    """build_report with the graph, the research service and the Reporter stood in. `stalls`: what the progress
    check finds, or the error it raises. Returns what the report run saw: the stored report, the Reporter's digest."""
    seen = {}

    async def none(*a, **k):
        return []

    async def progress(db, domain):
        if isinstance(stalls, Exception):
            raise stalls
        return {"warnings": stalls}

    async def changes_since(db, domain, start):
        return {k: [] for k in _LISTS} | (changes or {})

    async def totals(db, domain):
        return dict.fromkeys(("entity_count", "fact_count", "invalid_fact_count", "episode_count",
                              "pending_reviews"), 0)

    async def save(db, domain, report):
        seen["report"] = report
        return "r1"

    async def get(db, domain, uid):
        return seen["report"]

    async def line(db, domain):
        return ""

    async def reporter(text):
        seen["digest"] = text
        raise RuntimeError("no model here")        # the plain briefing, written from the numbers, then

    monkeypatch.setattr(digest, "load_domain", lambda d: {"config": {"description": "a test domain"}})
    monkeypatch.setattr(digest, "prune_entities", none)
    monkeypatch.setattr(digest, "_research_runs", none)
    monkeypatch.setattr(digest, "llm_usage", lambda *a: none())
    monkeypatch.setattr(digest, "write_briefing", reporter)
    monkeypatch.setattr(digest.learning, "progress", progress)
    monkeypatch.setattr(digest.exam, "line", line)
    for name, fn in (("repair_name_keys", none), ("changes_since", changes_since), ("domain_stats", totals),
                     ("save_report", save), ("get_report", get)):
        monkeypatch.setattr(digest.kgdb, name, fn)
    return seen


async def test_a_quiet_day_of_a_stalled_domain_is_briefed_as_a_stall_not_only_as_no_news(monkeypatch):
    seen = _stand_ins(monkeypatch, [PAGES, EXAM])
    r = await digest.build_report(object(), "d", 24, refresh=False)
    assert r["stats"]["stalls"] == [PAGES, EXAM]                  # the app shows them from here
    assert r["headline"] == "No new knowledge in the last 24 hours."
    assert r["briefing"].endswith("## Needs attention\n- No new page read for 4 days (last: 2026-10-16)\n"
                                  "- The exam was last sat 5 days ago (2026-10-15)")
    assert PAGES["message"] in r["spoken"] and EXAM["message"] in r["spoken"]
    assert "digest" not in seen                                   # nothing changed: no model call


async def test_the_reporter_is_told_of_the_stall_and_the_fallback_keeps_it(monkeypatch):
    fact = {"weight": 0.8, "fact": "A depends on B"}
    seen = _stand_ins(monkeypatch, [EXAM], {"facts_created": [fact]})
    r = await digest.build_report(object(), "d", 24, refresh=False)
    assert f"LEARNING STALLED (needs attention): {EXAM['message']}" in seen["digest"]
    assert r["briefing"].endswith(f"review items pending\n- {EXAM['message']}")
    assert r["spoken"].endswith(f"superseded. {EXAM['message']}.")          # read aloud too


async def test_a_learning_domain_or_a_failed_check_adds_nothing(monkeypatch):
    for stalls in ([], RuntimeError("database away")):            # a check that fails never costs the report
        seen = _stand_ins(monkeypatch, stalls)
        r = await digest.build_report(object(), "d", 24, refresh=False)
        assert r["stats"]["stalls"] == []
        assert r["briefing"] == r["spoken"] == "No new knowledge in the last 24 hours."
        assert "digest" not in seen
