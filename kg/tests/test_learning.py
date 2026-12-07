"""The learning cycle (core/learning.py): when a cycle is due, and what it reads as gaps. No database: stand-ins."""

from datetime import datetime, timezone

from core import learning
from core.learning import LearningError, check, due


def test_a_learning_cycle_is_due_once_per_slot_in_the_users_timezone():
    s = {"enabled": True, "times": ["03:00", "15:00"], "timezone": "America/New_York"}
    at = datetime(2026, 10, 13, 7, 10, tzinfo=timezone.utc)          # 03:10 in New York
    assert due(s, at, set()) == "2026-10-13 03:00"
    assert due(s, at, {"2026-10-13 03:00"}) is None                     # ran already
    assert due(s, datetime(2026, 10, 13, 8, 0, tzinfo=timezone.utc), set()) is None   # 04:00: window closed
    assert due({**s, "enabled": False}, at, set()) is None
    for bad in ({"times": ["9:00"]}, {"times": ["25:00"]}, {"timezone": "Mars/Base"}, {"curiosity": 9}):
        try:
            check(bad)
            raise AssertionError(bad)
        except LearningError:
            pass
    assert check({"times": ["15:00", "03:00", "03:00"]}) == {"times": ["03:00", "15:00"]}


def test_a_window_runs_past_midnight_and_keeps_the_day_it_started():
    s = {"enabled": True, "times": ["23:59"], "timezone": "UTC"}
    utc = lambda *a: datetime(*a, tzinfo=timezone.utc)                  # noqa: E731
    assert due(s, utc(2026, 10, 13, 23, 59), set()) == "2026-10-13 23:59"
    assert due(s, utc(2026, 10, 14, 0, 20), set()) == "2026-10-13 23:59"     # 21 minutes in, the next day
    assert due(s, utc(2026, 10, 14, 0, 20), {"2026-10-13 23:59"}) is None
    assert due(s, utc(2026, 10, 14, 0, 29), set()) is None                   # 30 minutes: closed
    late = {**s, "times": ["23:45"]}
    assert due(late, utc(2026, 10, 14, 0, 10), set()) == "2026-10-13 23:45"  # a full 30 minutes, not 14
    assert due(late, utc(2026, 10, 14, 0, 15), set()) is None
    assert due(late, utc(2026, 10, 13, 23, 44), set()) is None


class _DB:
    async def exists(self, domain):
        return True

    async def cypher(self, domain, query, **params):
        return []


async def test_a_question_is_paired_with_its_own_askers_answer(monkeypatch):
    web = [{"name": "web_search"}]
    turns = [{"user": "ann", "role": "user", "content": "Ann asks about HBM", "n": 1},
             {"user": "bob", "role": "user", "content": "Bob asks about CoWoS", "n": 2},
             {"user": "ann", "role": "assistant", "content": "…", "steps": web, "n": 3},     # answers Ann
             {"user": "bob", "role": "assistant", "content": "…", "steps": [], "n": 4},      # from the graph
             {"user": "ann", "role": "assistant", "content": "…", "steps": web, "n": 5}]     # no question before it

    async def find_docs(db, domain, type_, *a, **k):
        return [dict(t) for t in turns] if type_ == "ChatTurn" else []
    monkeypatch.setattr(learning.kgdb, "find_docs", find_docs)
    g = await learning.gaps(_DB(), "d")
    assert g["unanswered"] == ["Ann asks about HBM"]
    assert g["unanswered_total"] == 1
    # A person sees only their own unanswered questions; everyone's still feed the Strategist (user=None).
    assert (await learning.gaps(_DB(), "d", "bob"))["unanswered"] == []
    assert (await learning.gaps(_DB(), "d", "ann"))["unanswered"] == ["Ann asks about HBM"]


class _Stalled(_DB):
    """A domain whose newest finished page is `page` (what the database hands back for max(created_at))."""
    def __init__(self, page=None):
        self.page, self.queries = page, []

    async def sql(self, domain, query, **params):
        self.queries.append(query)
        return [{"last": self.page}]


def _progress(monkeypatch, sittings=(), paper=None, status="active", enabled=True, cycle=None, confirmed=None):
    async def history(db, domain, limit=60, **k):
        return [{"created_at": s} for s in sittings][-limit:]

    async def current(db, domain, kind="exam"):
        return paper

    async def get(db, domain):
        return {"status": status, "confirmed_at": confirmed}

    async def settings(db, domain):
        return {**learning.DEFAULTS, "enabled": enabled}

    async def last_cycle(db, domain):
        return cycle
    monkeypatch.setattr(learning.exam, "history", history)
    monkeypatch.setattr(learning.exam, "current", current)
    monkeypatch.setattr(learning.charter, "get", get)
    monkeypatch.setattr(learning, "settings", settings)
    monkeypatch.setattr(learning, "last_cycle", last_cycle)


NOON = datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc)


async def test_a_domain_that_stopped_reading_pages_and_sitting_its_exam_is_warned_about(monkeypatch):
    _progress(monkeypatch, sittings=["2026-10-14T03:00:00+00:00", "2026-10-15T04:00:00+00:00"],
              paper={"created_at": "2026-10-01T00:00:00+00:00"})
    db = _Stalled("2026-10-16T12:00:00")                       # no zone: UTC
    p = await learning.progress(db, "d", NOON, 72)
    assert "status = 'done'" in db.queries[0]                 # failed reads are not progress
    assert p["last_page"] == "2026-10-16T12:00:00+00:00" and p["last_exam"] == "2026-10-15T04:00:00+00:00"
    assert [(w["kind"], w["hours"]) for w in p["warnings"]] == [("pages", 96), ("exam", 128)]
    assert p["warnings"][0]["message"] == "No new page read for 4 days (last: 2026-10-16)"
    assert p["warnings"][1]["message"] == "The exam was last sat 5 days ago (2026-10-15)"
    # Within the set time: nothing. Exactly at it: nothing yet.
    assert (await learning.progress(db, "d", NOON, 200))["warnings"] == []
    assert [w["kind"] for w in (await learning.progress(db, "d", NOON, 96))["warnings"]] == ["exam"]
    assert (await learning.progress(db, "d", NOON, 0))["warnings"] == []          # 0: never


async def test_no_stall_warning_while_learning_is_off_or_where_nothing_was_due(monkeypatch):
    old = _Stalled(1760000000000)                              # a datetime's milliseconds: 2025-10-09
    _progress(monkeypatch, enabled=False, paper={"created_at": "2026-01-01T00:00:00+00:00"})
    p = await learning.progress(old, "d", NOON, 72)
    assert p["warnings"] == [] and p["last_page"].startswith("2025-10-09")       # still told, never warned
    # No charter in force: no exam is sat, so its age is no warning. A new domain without a cycle: no page warning.
    _progress(monkeypatch, paper={"created_at": "2026-01-01T00:00:00+00:00"}, status="draft")
    assert (await learning.progress(_Stalled(), "d", NOON, 72))["warnings"] == []
    _progress(monkeypatch)                                       # no exam set at all
    assert (await learning.progress(_Stalled("2026-10-20T00:00:00Z"), "d", NOON, 72))["warnings"] == []


async def test_a_cycle_that_read_nothing_and_an_exam_never_sat_are_stalls_too(monkeypatch):
    _progress(monkeypatch, paper={"created_at": "2026-10-10T12:00:00+00:00"},
              cycle={"started_at": "2026-10-18T03:00:00-04:00"})      # the research service writes local time
    p = await learning.progress(_Stalled(), "d", NOON, 48)
    assert [(w["kind"], w["hours"], w["message"]) for w in p["warnings"]] == [
        ("pages", 53, "No page read yet, 2 days after learning started"),
        ("exam", 240, "The exam was set 10 days ago and never sat")]
    assert p["last_page"] is None and p["last_exam"] is None
    # A first research that never read a page records no cycle: counted from the charter's confirmation.
    _progress(monkeypatch, confirmed="2026-10-15T12:00:00+00:00")
    p = await learning.progress(_Stalled(), "d", NOON, 48)
    assert [(w["kind"], w["hours"], w["since"]) for w in p["warnings"]] == [("pages", 120, "2026-10-15T12:00:00+00:00")]

    class Gone(_DB):
        async def exists(self, domain):
            return False
    assert (await learning.progress(Gone(), "d", NOON, 48))["warnings"] == []
