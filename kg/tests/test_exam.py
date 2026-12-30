"""The exam (core/exam.py): written from authoritative sources and kept only where the source states it, its sources
held out from research, graded against reference answers from the graph's facts alone, scored the same way every
time — and a practice set from other sources, whose open questions are handed to the learning cycle. The model, the
web and Graph RAG are stood in; db tests use a throwaway database (conftest.scratch)."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from core import charter, curve, exam, kg, learning, snapshot, stats
from core import database as kgdb
from core.exam import CoreExam, Grade, Pick, Plan, Verdict, Written

CHARTER = {"goal": "Know which treatments slow decline", "depth": "expert",
           "questions": ["Which drugs slow Alzheimer's decline?", "What do blood tests show?"]}
FDA = "https://www.fda.gov/news/leqembi"
FORUM = "https://forum.example/thread"
PAGE = ("The FDA approved Leqembi (lecanemab), an antibody against amyloid beta, in July 2023. In the Clarity AD trial "
        "it slowed decline by 27% over 18 months. ") * 10


def test_the_exam_is_set_again_only_when_the_charters_questions_or_depth_change():
    basis = exam._basis(CHARTER)
    assert exam._basis({**CHARTER, "goal": "something else", "scope": ["x"]}) == basis
    assert exam._basis({**CHARTER, "questions": CHARTER["questions"][:1]}) != basis
    assert exam._basis({**CHARTER, "depth": "overview"}) != basis


def test_questions_asking_the_same_thing_in_other_words_are_alike():
    assert exam._alike("Which antibody was approved first?", "which antibody was approved first of all")
    assert not exam._alike("Which antibody was approved first?", "Which blood marker predicts amyloid?")
    assert exam._alike("Γιατί πέφτει η απόδοση του HBM4;", "Γιατί πέφτει η απόδοση του HBM4 τελικά;")   # any script


async def test_nothing_found_scores_nothing_without_asking_the_model():
    v = await exam._grade("d", {"question": "Which drug was approved?", "answer": "Leqembi"}, [])
    assert v.points == 0 and v.facts == []


class _Agent:
    """Stands in for pydantic-ai by output type: the search plan, the pick, the questions written from a page, and a
    verdict per question (by its text). Every prompt it is given is kept."""
    verdicts: dict[str, Verdict] = {}
    prompts: list[tuple[str, str]] = []
    written = CoreExam(
        basic=Written(question="What kind of drug is Leqembi?", answer="An antibody against amyloid beta",
                      statement="Leqembi is an antibody against amyloid beta."),
        working=Written(question="How much did Leqembi slow decline in Clarity AD?", answer="27% over 18 months",
                        statement="In Clarity AD, Leqembi slowed decline by 27% over 18 months."),
        deep=Written(question="Why was Leqembi's approval disputed?", answer="Brain swelling risks",
                     statement="Leqembi's approval was disputed over brain swelling."))   # the page doesn't say it

    def __init__(self, *a, output_type, system_prompt, retries=1, **kw):
        self.output_type, self.system, self.retries = output_type, system_prompt, retries
        self.checks = []

    def output_validator(self, fn):
        self.checks.append(fn)
        return fn

    async def run(self, prompt):
        _Agent.prompts.append((self.system, prompt))
        if self.output_type is Plan:
            out = Plan(cores=[{"core": 1, "queries": ["alzheimer drugs review", "Alzheimer Medikamente"]},
                              {"core": 2, "queries": ["alzheimer blood test"]}])
        elif self.output_type is Pick:
            out = Pick(picks=[1, 2, 1])   # the first listed: the FDA's page (the forum, already read, is left out)
        elif self.output_type is CoreExam:
            out = _Agent.written
        else:   # the graph's answer, then its grade — each from the question's verdict
            v = _Agent.verdicts[prompt.split("\n")[0].removeprefix("QUESTION: ")]
            out = (v.answer + "".join(f" [{n}]" for n in v.facts)) if self.output_type is str else \
                Grade(points=v.points, conflict=v.conflict)
        for check in self.checks:
            out = check(out)
        return type("Run", (), {"output": out})


async def test_an_answer_resting_on_no_fact_earns_nothing(monkeypatch):
    monkeypatch.setattr(exam, "Agent", _Agent)
    _Agent.prompts = []
    _Agent.verdicts = {"q": Verdict(points=2, answer="From memory.", facts=[7])}   # fact 7 doesn't exist
    v = await exam._grade("d", {"question": "q", "answer": "a"}, [{"fact": "Something."}])
    assert v.points == 0 and v.facts == []
    assert len(_Agent.prompts) == 1                      # never graded: nothing to compare


async def test_an_answer_the_model_fails_to_shape_is_asked_once_more(monkeypatch):
    """One answer the model can't shape must not stop the exam: it is asked again, with more retries."""
    tries = []

    class Agent(_Agent):
        async def run(self, prompt):
            tries.append(self.retries)
            if len(tries) == 1:
                raise exam.UnexpectedModelBehavior("Exceeded maximum output retries (2)")
            return type("Run", (), {"output": "Leqembi is an antibody [1]."})
    monkeypatch.setattr(exam, "Agent", Agent)
    v = await exam._grade("d", {"question": "What is Leqembi?"}, [{"fact": "Leqembi is an antibody."}])
    assert v.answer == "Leqembi is an antibody." and v.facts == [1] and tries == [2, 4]


async def test_the_graph_is_answered_and_graded_at_temperature_zero(monkeypatch):
    """One graph scored 41, 23 and 36 at temperature 0.1 (2026-10-28): the same graph must get the same score."""
    temperatures = []

    class Agent(_Agent):
        def __init__(self, *a, model_settings, **kw):
            super().__init__(*a, **kw)
            temperatures.append(model_settings.get("temperature"))

        async def run(self, prompt):
            if "REFERENCE" not in prompt:
                return type("Run", (), {"output": "Leqembi is an antibody [1]."})
            return type("Run", (), {"output": Grade(points=2)})
    monkeypatch.setattr(exam, "Agent", Agent)
    v = await exam._grade("d", {"question": "What is Leqembi?", "answer": "An antibody"},
                          [{"fact": "Leqembi is an antibody."}])
    assert v.points == 2 and temperatures == [0.0, 0.0]          # the answer, then its grade


async def test_the_grade_is_asked_of_the_graders_model_and_the_answer_of_the_examiners(monkeypatch):
    """A judge prefers answers it wrote itself: LLM_MODEL_GRADER lets a model of another family grade them."""
    asked = []

    class Agent(_Agent):
        def __init__(self, model, *a, name, **kw):
            super().__init__(*a, **kw)
            asked.append((model, name))

        async def run(self, prompt):
            if "REFERENCE" not in prompt:
                return type("Run", (), {"output": "Leqembi is an antibody [1]."})
            return type("Run", (), {"output": Grade(points=2)})
    monkeypatch.setattr(exam, "Agent", Agent)
    monkeypatch.setattr(exam, "MODEL", "the examiner's model")
    monkeypatch.setattr(exam, "GRADE_MODEL", "the grader's model")
    await exam._grade("d", {"question": "What is Leqembi?", "answer": "An antibody"},
                      [{"fact": "Leqembi is an antibody."}])
    assert asked ==[("the examiner's model", "examiner"), ("the grader's model", "grader")]


def test_a_grader_set_apart_is_another_grader_and_unset_the_grades_already_given_stand():
    assert exam._graded_by("ollama:local-model") != exam._graded_by("anthropic:claude-opus-5-5")
    if exam.MODELS["grader_model"] == exam.MODELS["answer_model"]:   # no LLM_MODEL_GRADER of its own
        assert exam.GRADER == exam._graded_by(exam.MODEL)
    examiner = exam._graded_by(exam.MODEL)
    # A sitting from before graders were recorded was graded by the examiner's model.
    assert exam._comparable({"version": 2}, {"version": 2, "grader": examiner})
    assert not exam._comparable({"version": 2}, {"version": 2, "grader": "another"})
    assert not exam._comparable({"version": 1, "grader": examiner}, {"version": 2, "grader": examiner})


def test_the_graphs_answer_is_read_with_the_facts_it_cites():
    """The model answers in a sentence citing [n] — or with a "facts: [1, 8]" line (measured 2026-10-28)."""
    text = "HBM4 moves over 2 TB/s per stack through an interface twice as wide, 2,048 bits [1][8].\n\nfacts: [1, 8]"
    assert exam._cited(text, 15) == ("HBM4 moves over 2 TB/s per stack through an interface twice as wide, 2,048 bits.",
                                     [1, 8])
    assert exam._cited("Approved in 2023 [2][99].", 5) == ("Approved in 2023.", [2])   # no fact 99
    assert exam._cited("The facts don't say.", 5) == ("The facts don't say.", [])


def test_a_graph_sitting_from_before_answerers_keeps_its_verdicts():
    """What a verdict follows from is hashed as before answerers were pluggable: no stored verdict is asked again."""
    q = {"question": "What kind of drug is Leqembi?", "answer": "An antibody against amyloid beta"}
    assert exam._evidence(q, [{"uid": "f1", "fact": "Leqembi is an anti-amyloid antibody."}]) == "7947aaa246c3fc6f"


def _items(points: list[int], per_page: int = 1) -> list[dict]:
    return [{"id": f"q{i}", "points": p, "source": {"url": f"https://a.example/{i // per_page}", "title": ""}}
            for i, p in enumerate(points)]


def test_a_score_comes_with_a_range_and_questions_from_one_page_count_as_fewer():
    """Where the score could lie on another draw of questions: a Wilson interval on the questions' effective number.
    Questions written from one page rise and fall together — counted as independent they would claim more certainty
    than they hold."""
    half = [2] * 10 + [0] * 10
    apart = exam.score_range(_items(half))
    # 20 pages of one question each: the clustered variance is the plain one times 20/19 — 19 questions' worth.
    assert apart == [round(100 * x) for x in stats.wilson(0.5, 19)]
    assert apart[0] < 50 < apart[1]
    # The same answers, two questions from each page and the two alike: 10 pages, 9 questions' worth — wider.
    paired = exam.score_range(_items([2, 2] * 5 + [0, 0] * 5, per_page=2))
    assert paired == [round(100 * x) for x in stats.wilson(0.5, 9)]
    assert paired[0] < apart[0] and paired[1] > apart[1]
    # More questions, a narrower range.
    more = exam.score_range(_items(half * 4))
    assert apart[0] < more[0] < 50 < more[1] < apart[1]
    # Nothing answered is not certainly nothing: the range still reaches above 0.
    nothing = exam.score_range(_items([0] * 20))
    assert nothing[0] == 0 < nothing[1] < 25
    # No questions, or all from one page: no spread between pages to measure.
    assert exam.score_range([]) is None and exam.score_range(_items(half, per_page=20)) is None


def test_the_graphs_lead_over_a_baseline_is_paired_on_the_same_questions():
    """The lead in points with a 95 % range from the differences question by question: what the two share cancels
    out, so a lead a few points wide can be told from noise where the two scores' ranges overlap."""
    graph = [2] * 36 + [1] * 12 + [0] * 12
    other = [2] * 30 + [0] * 6 + [1] * 12 + [0] * 12   # behind the graph on six questions, alike on the rest
    pairs = [(f"https://a.example/{i}", g, b) for i, (g, b) in enumerate(zip(graph, other))]
    found = exam._lead(pairs)
    assert found["lead"] == 10 and 0 < found["lead_range"][0] < 10 < found["lead_range"][1]
    # Each one's own range spans the other's score: compared apart, the two would look the same.
    mine, theirs = exam.score_range(_items(graph)), exam.score_range(_items(other))
    assert mine[0] < exam._score(other) and theirs[1] > exam._score(graph)
    # Ahead on as many questions as behind: no measured difference.
    even = exam._lead([(f"p{i}", g, b) for i, (g, b) in enumerate([(2, 0), (0, 2)] * 5)])
    assert even["lead"] == 0 and even["lead_range"][0] < 0 < even["lead_range"][1]
    assert exam._lead([]) == {"lead": None, "lead_range": None}


async def test_an_unknown_answerer_never_sits():
    with pytest.raises(exam.ExamError, match="graph"):
        await exam.take(None, "d", by="nobody")
    assert not exam.running("d")


async def test_the_head_reads_the_exams_score_but_never_its_questions_or_their_answers(monkeypatch):
    """The Head assigns research and stores findings: shown the exam's open questions and what their sources say
    (as it was until 2026-12-13), it could steer research by the exam. Its questions to research are the practice
    set's."""
    def item(question, points, conflict=False):
        return {"question": question, "reference": "27% over 18 months", "answer": "No benefit.", "points": points,
                "conflict": conflict}
    runs = {"exam": {"version": 2, "score": 25, "created_at": "2026-12-01T00:00:00Z", "answered": 0, "partial": 1,
                     "open": 1, "conflicts": 1, "cores": [{"core": 1, "question": "Which drugs?", "score": 25,
                                                           "status": "partial"}],
                     "items": [item("How much did Leqembi slow decline?", 0, True), item("What is Leqembi?", 1)]},
            "practice": {"version": 4, "items": [item("Who can take Leqembi?", 1), item("How is Leqembi given?", 0, True),
                                                 item("Which trial tested Leqembi?", 2)]}}

    async def latest(db, d, kind="exam", by="graph"):
        return runs.get(kind)

    async def history(db, d, limit=60, kind="exam", by="graph"):
        return [{"version": 1, "score": 60}, {"version": 2, "score": 10}, {"version": 2, "score": 25}]

    async def current(db, d, kind="exam"):
        return {"version": 4}
    resit = {"value": None}

    async def noise(db, d):
        return resit["value"]
    monkeypatch.setattr(exam, "latest", latest)
    monkeypatch.setattr(exam, "history", history)
    monkeypatch.setattr(exam, "current", current)
    monkeypatch.setattr(exam, "noise", noise)
    seen = await exam.results(None, "d")
    assert (seen["score"], seen["first_score"], seen["sittings"], seen["conflicts"]) == (25, 10, 2, 1)
    assert seen["noise_floor"] is None and seen["change_within_noise"] is None   # no resit yet: nothing to read it by
    resit["value"] = {"kind": "exam", "version": 2, "grader": exam._graded_by(exam.MODEL), "spread": 20, "sd": 10.0,
                      "running": False, "graph_moved": False, "sittings": [{}, {}, {}],
                      "started_at": "2026-12-02T08:00:00Z", "finished_at": "2026-12-02T09:00:00Z"}
    seen = await exam.results(None, "d")
    assert seen["noise_floor"] == {"spread": 20, "sittings": 3, "measured_at": "2026-12-02T09:00:00Z"}
    assert seen["change_within_noise"] is True             # 10 → 25 is no more than the score moves by itself
    resit["value"]["spread"] = 6
    assert (await exam.results(None, "d"))["change_within_noise"] is False
    assert seen["score_range"] == exam.score_range(runs["exam"]["items"])   # how far two questions let it move
    assert seen["score_range"][0] <= 25 <= seen["score_range"][1]
    assert seen["cores"] == [{"question": "Which drugs?", "score": 25, "status": "partial"}]   # the charter's own
    assert seen["open_questions"] == ["How is Leqembi given?", "Who can take Leqembi?"]         # practice, open first
    assert seen["contradicted"] == [{"question": "How is Leqembi given?", "graph_says": "No benefit."}]
    shown = json.dumps(seen)
    assert "slow decline" not in shown and "What is Leqembi?" not in shown and "27%" not in shown
    runs["practice"]["version"] = 3          # a practice sitting of an older set: its questions no longer count
    seen = await exam.results(None, "d")
    assert seen["open_questions"] == [] and seen["contradicted"] == []
    del runs["exam"]["conflicts"]            # a sitting stored without the count still reads
    assert (await exam.results(None, "d"))["conflicts"] == 0
    del runs["exam"]
    assert await exam.results(None, "d") is None


@pytest.fixture
def stored(monkeypatch):
    """The domain's Setting and ExamVersion documents, with the database stood in."""
    docs: dict[str, list[dict]] = {"Setting": [], "ExamVersion": []}

    async def find_docs(db, d, type_, fields=(), where="", order="", limit=100, **params):
        rows = [r for r in docs[type_] if all(r[k.removeprefix("p_")] == v for k, v in params.items())]
        return sorted(rows, key=lambda r: r.get("version") or 0)[:limit]

    async def insert_doc(db, d, type_, doc, fields=()):
        docs[type_].append(json.loads(json.dumps({"uid": f"{type_}{len(docs[type_])}", **doc})))
        return docs[type_][-1]

    async def update_doc(db, d, type_, uid, changes, fields=()):
        next(r for r in docs[type_] if r["uid"] == uid).update(json.loads(json.dumps(changes)))
        return True

    async def exists(d):
        return True
    monkeypatch.setattr(exam.kgdb, "find_docs", find_docs)
    monkeypatch.setattr(exam.kgdb, "insert_doc", insert_doc)
    monkeypatch.setattr(exam.kgdb, "update_doc", update_doc)
    return SimpleNamespace(exists=exists), docs


def _a_set(version, created_at, questions):
    return {"version": version, "basis": "b", "grounded": exam.GROUNDED, "created_at": created_at,
            "cores": CHARTER["questions"], "unsourced": [],
            "questions": [{**q, "source": {"url": f"https://a.example/{q['id']}", "title": ""}} for q in questions]}


async def test_a_replaced_version_is_kept_as_it_was_set_with_its_date_and_its_sources_sketches(stored):
    db, docs = stored
    first = _a_set(1, "2026-01-01T00:00:00+00:00", QUESTIONS)
    await exam._save(db, "d", first)
    assert docs["ExamVersion"] == [] and await exam.versions(db, "d") == [
        {"version": 1, "set_at": first["created_at"], "replaced_at": None, "questions": 2, "sources": 2}]
    await exam._store(db, "d", exam.SKETCHES, {"https://a.example/q1": {"n": 1}, "https://other.example/": {"n": 2}})

    dropped = await exam.remove(db, "d", "q1")            # the user drops a question: version 2
    assert dropped["version"] == 2
    third = _a_set(3, "2026-03-01T00:00:00+00:00", QUESTIONS[:1])
    await exam._save(db, "d", third)                      # a new set: version 3
    await exam._save(db, "d", {**third, "unsourced": [2]})   # the same version saved again replaces nothing

    assert [(v["version"], v["questions"], v["replaced_at"] is None) for v in await exam.versions(db, "d")] == [
        (1, 2, False), (2, 1, False), (3, 1, True)]
    was = await exam.version(db, "d", 1)
    assert {k: was[k] for k in first} == first and was["replaced_at"]      # untouched: questions, answers, sources
    kept = docs["ExamVersion"][0]
    assert kept["set_at"] == first["created_at"] and kept["sketches"] == {"https://a.example/q1": {"n": 1}}
    assert (await exam.version(db, "d", 3))["replaced_at"] is None and await exam.version(db, "d", 9) is None
    assert await exam.versions(db, "d", "practice") == []                  # each set keeps its own versions


async def test_a_version_kept_before_a_save_that_failed_is_not_kept_twice(stored, monkeypatch):
    db, docs = stored
    await exam._save(db, "d", _a_set(1, "2026-01-01T00:00:00+00:00", QUESTIONS))
    store = exam._store

    async def fails(db, d, key, value, doc=None):
        raise RuntimeError("the database went away")
    monkeypatch.setattr(exam, "_store", fails)
    with pytest.raises(RuntimeError):
        await exam._save(db, "d", _a_set(2, "2026-02-01T00:00:00+00:00", QUESTIONS[:1]))
    assert (await exam.current(db, "d"))["version"] == 1 and len(docs["ExamVersion"]) == 1
    assert [(v["version"], v["replaced_at"]) for v in await exam.versions(db, "d")] == [(1, None)]   # still current
    docs["ExamVersion"][0]["replaced_at"] = "then"
    monkeypatch.setattr(exam, "_store", store)
    await exam._save(db, "d", _a_set(2, "2026-02-01T00:00:00+00:00", QUESTIONS[:1]))
    assert [v["version"] for v in await exam.versions(db, "d")] == [1, 2] and len(docs["ExamVersion"]) == 1
    assert docs["ExamVersion"][0]["replaced_at"] != "then"                 # replaced when it really was


async def test_a_replaced_versions_sources_stay_held_out_with_the_sketches_kept_with_it(stored, monkeypatch):
    db, docs = stored
    Q1, Q2, NEW = "https://a.example/q1", "https://a.example/q2", "https://b.example/new"
    await exam._save(db, "d", _a_set(1, "2026-01-01T00:00:00+00:00", QUESTIONS))
    await exam._store(db, "d", exam.SKETCHES, {Q1: {"n": 1}})
    await exam.remove(db, "d", "q1")                      # version 2: without q1 and its source
    second = _a_set(3, "2026-03-01T00:00:00+00:00", QUESTIONS[:1])
    second["questions"][0]["source"]["url"] = NEW
    await exam._save(db, "d", second)                     # version 3: from another page

    assert await exam.held_out(db, "d") == {Q1, Q2, NEW}  # research still skips what versions 1 and 2 were set from
    assert await exam._replaced(db, "d", "practice") == {}

    fetched = []

    async def fetch(url):
        fetched.append(url)
        return {"status": "full", "markdown": "A page. " * 200}
    monkeypatch.setattr(exam, "_fetch", fetch)
    next(r for r in docs["Setting"] if r["key"] == exam.SKETCHES)["value"] = {}   # the live sketches lost
    held = await exam.held_sketches(db, "d")
    assert held[Q1] == {"n": 1} and held[Q2] == {} and list(held) == sorted([Q1, Q2, NEW])
    await exam._sketch_sources(db, "d")
    # q1's page is not read again (its sketch was kept), nor q2's: a replaced version's page that has no sketch
    # stays held by its address — only the current set's sources are read to sketch them.
    assert fetched == [NEW]
    held = await exam.held_sketches(db, "d")
    assert held[Q1] == {"n": 1} and held[NEW].get("sketch") and held[Q2] == {}


async def test_practice_is_not_set_from_a_replaced_exams_sources(stored, monkeypatch):
    db, docs = stored
    await exam._save(db, "d", _a_set(1, "2026-01-01T00:00:00+00:00", QUESTIONS))
    await exam.remove(db, "d", "q1")
    seen = {}

    async def read_pages(db, d):
        return {}

    async def ask(*a, **k):
        return exam.Plan(cores=[])

    async def candidates(db, d, queries, taken=frozenset()):
        seen["taken"] = set(taken)
        return []
    monkeypatch.setattr(exam.kg, "read_pages", read_pages)
    monkeypatch.setattr(exam, "_ask", ask)
    monkeypatch.setattr(exam, "_candidates", candidates)
    await exam._set(db, "d", CHARTER, await exam.current(db, "d"), 2, "exam")
    assert seen["taken"] == {"https://a.example/q1", "https://a.example/q2"}   # the dropped question's page too


class _Pages(exam.Answerer):
    """Stands in for a baseline: stored pages, one of which holds the first question's answer."""
    name = "pages"
    prompt = "Answer from the numbered PASSAGES only."
    label = "PASSAGES"
    nothing = "No page holds it."

    async def context(self, db, domain, q):
        return [{"uid": "ep1", "text": "Leqembi is an antibody."}] if q["question"].startswith("What kind") else []

    def text(self, item):
        return item["text"]


QUESTIONS = [{"id": "q1", "core": 1, "question": "What kind of drug is Leqembi?", "answer": "An antibody"},
             {"id": "q2", "core": 1, "question": "How much did Leqembi slow decline in Clarity AD?",
              "answer": "27% over 18 months"}]


@pytest.fixture
def sittings(monkeypatch):
    """Sittings of a two-question exam with the database, Graph RAG and the model stood in: the stored runs."""
    runs: list[dict] = []

    async def ensure(db, d, fresh, kind):
        return {"version": 1, "cores": CHARTER["questions"][:1], "questions": QUESTIONS}

    async def find_docs(db, d, type_, fields=(), where="", order="", limit=100, **params):
        if "batch" in params:   # the sittings of one comparison, in the order they sat
            return sorted((r for r in runs if r.get("batch") == params["batch"]), key=lambda r: r["n"])[:limit]
        for mark in ("resit", "curve"):   # the sittings of one resit or curve, in the order they sat
            if f"p_{mark}" in params:
                return sorted((r for r in runs if r.get(mark) == params[f"p_{mark}"]), key=lambda r: r["n"])[:limit]
        by = None if "answerer IS NULL" in where else params["answerer"]
        mine = [r for r in runs if "kind" not in r and r.get("answerer") == by
                and not any(r.get(mark) and f"`{mark}` IS NULL" in where for mark in ("resit", "curve"))]
        return sorted(mine, key=lambda r: -r["n"])[:limit]

    async def insert_doc(db, d, type_, doc, fields=()):
        runs.append({**doc, "uid": f"run{len(runs)}"})
        return runs[-1]

    async def domain_stats(db, d):
        return {"entity_count": 3, "fact_count": 2}

    async def query(db, d, question, k):
        return {"facts": [{"uid": "f1", "fact": "Leqembi is an antibody that slowed decline by 27%.", "sources": ["e"]}]}
    monkeypatch.setattr(exam, "ensure", ensure)
    monkeypatch.setattr(exam.kgdb, "find_docs", find_docs)
    monkeypatch.setattr(exam.kgdb, "insert_doc", insert_doc)
    monkeypatch.setattr(exam.kgdb, "domain_stats", domain_stats)
    monkeypatch.setattr(exam.kg, "query", query)
    monkeypatch.setattr(exam, "Agent", _Agent)
    _Agent.prompts = []
    return runs


async def test_each_answerer_sits_the_same_exam_and_keeps_its_own_series(monkeypatch, sittings):
    """The graph is one answerer: another sits the same questions, graded the same way, and its sittings never stand
    in the graph's scores, the briefing, or the verdicts the graph's next sitting keeps."""
    monkeypatch.setitem(exam.ANSWERERS, "pages", _Pages())
    _Agent.verdicts = {q["question"]: Verdict(points=2, answer="As the source says.", facts=[1]) for q in QUESTIONS}

    graph = await exam.take(None, "d")
    pages = await exam.take(None, "d", by="pages")
    assert "answerer" not in graph and pages["answerer"] == "pages"
    assert (graph["score"], pages["score"]) == (100, 50)
    assert pages["items"][1]["answer"] == "No page holds it." and pages["items"][0]["facts"] == ["ep1"]
    # It answered from what it was shown, in its own words; the grader is the same for everyone.
    shown = [p for system, p in _Agent.prompts if system == _Pages.prompt]
    assert shown == ["QUESTION: What kind of drug is Leqembi?\n\nPASSAGES:\n[1] Leqembi is an antibody."]
    assert {x["grader"] for x in graph["items"] + pages["items"]} == {exam.GRADER}
    # Each series is its own: the graph's next sitting keeps its verdicts (nothing asked), the scores are the graph's.
    _Agent.prompts = []
    await exam.take(None, "d")
    assert _Agent.prompts == []
    assert [h["score"] for h in await exam.history(None, "d")] == [100, 100]
    assert [h["score"] for h in await exam.history(None, "d", by="pages")] == [50]
    assert (await exam.latest(None, "d", by="pages"))["uid"] == pages["uid"]
    assert "100/100 (was 100)" in await exam.line(None, "d")


async def test_a_sitting_records_who_graded_it_and_another_grader_starts_the_score_anew(monkeypatch, sittings):
    """Each sitting records the model that wrote its answers and the one that graded them. A new grader grades every
    answer anew, and the briefing never reads the score it moves as something the graph learned."""
    _Agent.verdicts = {q["question"]: Verdict(points=2, answer="As the source says.", facts=[1]) for q in QUESTIONS}
    monkeypatch.setattr(exam, "MODELS", {"answer_model": "ollama:local-model", "grader_model": "ollama:local-model"})
    first = await exam.take(None, "d")
    assert (first["grader"], first["answer_model"], first["grader_model"]) == (
        exam.GRADER, "ollama:local-model", "ollama:local-model")

    monkeypatch.setattr(exam, "GRADER", exam._graded_by("anthropic:claude-opus-5-5"))
    monkeypatch.setattr(exam, "MODELS", {"answer_model": "ollama:local-model",
                                         "grader_model": "anthropic:claude-opus-5-5"})
    _Agent.verdicts = {q["question"]: Verdict(points=1, answer="As the source says.", facts=[1]) for q in QUESTIONS}
    _Agent.prompts = []
    second = await exam.take(None, "d")
    assert sum("REFERENCE" in p for _, p in _Agent.prompts) == 2      # the same answers, graded anew
    assert second["score"] == 50 and second["grader_model"] == "anthropic:claude-opus-5-5"
    assert [(h["score"], h["grader_model"]) for h in await exam.history(None, "d")] == [
        (100, "ollama:local-model"), (50, "anthropic:claude-opus-5-5")]
    assert "50/100, 95 % range" in await exam.line(None, "d")          # no "(was 100)": another grader
    await exam.take(None, "d")
    assert "50/100 (was 50)" in await exam.line(None, "d")


async def test_the_model_alone_sits_the_exam_shown_nothing_and_is_graded_as_it_answers(monkeypatch, sittings):
    """Closed book: no graph, no citations — the model answers from what it knows, the same grader grades it. Its
    next sitting keeps its verdicts; a new answer it writes is graded the way the same answer was before."""
    async def no_graph(*a):
        raise AssertionError("the model alone never reads the graph")
    monkeypatch.setattr(exam.kg, "query", no_graph)
    _Agent.verdicts = {QUESTIONS[0]["question"]: Verdict(points=2, answer="An antibody against amyloid."),
                       QUESTIONS[1]["question"]: Verdict(points=0, answer="I don't know.")}

    run = await exam.take(None, "d", by="closed_book")
    assert run["answerer"] == "closed_book" and (run["score"], run["answered"], run["open"]) == (50, 1, 1)
    assert [x["answer"] for x in run["items"]] == ["An antibody against amyloid.", "I don't know."]
    assert all(x["facts"] == [] and x["grader"] == exam.GRADER for x in run["items"])
    asked = [p for system, p in _Agent.prompts if system == exam.CLOSED]
    assert asked == [f"QUESTION: {q['question']}" for q in QUESTIONS]          # shown nothing but the question
    assert sum(system == exam.COMPARE for system, _ in _Agent.prompts) == 2    # both graded, citing nothing
    assert await exam.history(None, "d") == []                                # never the graph's series

    _Agent.prompts = []
    assert (await exam.take(None, "d", by="closed_book"))["score"] == 50 and _Agent.prompts == []
    # A new prompt is asked again; the same answer keeps its grade (nothing graded anew).
    monkeypatch.setattr(exam.ClosedBook, "prompt", exam.CLOSED + " Be brief.")
    again = await exam.take(None, "d", by="closed_book")
    assert again["score"] == 50 and {system for system, _ in _Agent.prompts} == {exam.CLOSED + " Be brief."}


async def test_plain_rag_is_shown_the_closest_passages_up_to_the_graphs_characters(monkeypatch, sittings):
    """Plain RAG over the same pages: its pages are cut before the sitting, each question searched by the graph's own
    search texts, and shown passages up to as many characters as the graph's facts for it — none where the graph has
    none. Graded by the same grader, in a series of its own."""
    fact = "Leqembi is an antibody that slowed decline by 27%."
    passage = {"uid": "ep1:p0", "episode": "ep1", "text": "Leqembi is an antibody against amyloid beta. It slowed "
                                                           "decline by 27% in Clarity AD.", "similarity": 0.8}
    prepared, searched = [], []

    async def query(db, d, question, k):
        return {"facts": [{"uid": "f1", "fact": fact}] if question.startswith("What kind") else []}

    async def index(db, d):
        prepared.append(d)

    async def search_vectors(db, d, question):
        searched.append(question)
        return [[1.0], [0.5]]

    async def search_passages(db, d, vector, k):
        return [passage]
    monkeypatch.setattr(exam.kg, "query", query)
    monkeypatch.setattr(exam.passages, "index", index)
    monkeypatch.setattr(exam.passages.kg, "search_vectors", search_vectors)
    monkeypatch.setattr(exam.passages.kgdb, "search_passages", search_passages)
    _Agent.verdicts = {q["question"]: Verdict(points=2, answer="An antibody.", facts=[1]) for q in QUESTIONS}

    run = await exam.take(None, "d", by="plain_rag")
    assert prepared == ["d"] and searched == [QUESTIONS[0]["question"]]
    shown = [p for system, p in _Agent.prompts if system == exam.RAG]
    assert shown == [f"QUESTION: {QUESTIONS[0]['question']}\n\nPASSAGES:\n[1] Leqembi is an antibody against amyloid "
                     "beta. It"]                                  # 50 characters, as many as the graph's fact
    assert run["answerer"] == "plain_rag" and (run["score"], run["answered"], run["open"]) == (50, 1, 1)
    assert run["items"][0]["facts"] == ["ep1:p0"] and run["items"][0]["sources"] == 1
    assert run["items"][1]["answer"] == exam.PLAIN_RAG.nothing
    assert {x["grader"] for x in run["items"]} == {exam.GRADER}
    assert await exam.history(None, "d") == [] and [h["score"] for h in await exam.history(None, "d", by="plain_rag")] \
        == [50]
    # The same passages next time: the verdict is kept, nothing asked.
    _Agent.prompts = []
    assert (await exam.take(None, "d", by="plain_rag"))["score"] == 50 and _Agent.prompts == []


async def test_live_search_reads_the_web_when_asked_but_never_an_exam_source_or_a_copy(monkeypatch, sittings):
    """Live search, no graph: each question searched on the web as it is asked, the first readable pages read and
    their closest passages shown, up to a fixed budget. An exam source is never read — under its own address, where a
    redirect lands, or copied under another — and a search the engines refused is not graded, not scored nothing."""
    article = " ".join(f"In cohort {i} lecanemab slowed decline by {i % 30} percent over 18 months." for i in range(80))
    clinic = "Leqembi is an antibody against amyloid beta.\n\n" + " ".join(
        f"Visiting hours on day {i} run from nine to five." for i in range(40))
    sites = {"https://mirror.example/leqembi": f"Health News\n{article}",         # a copy of the exam's source
             "https://short.example/x": "https://short.example/x", "https://clinic.example/leqembi": clinic}
    fetched, real = [], httpx.AsyncClient

    async def no_graph(*a):
        raise AssertionError("live search never reads the graph")

    async def held_sketches(db, d):
        return {FDA: exam._sketch({"markdown": article})}

    def search(request):    # research's /search: q1 finds pages; q2 finds nothing while engines refuse
        if request.url.params["q"] == QUESTIONS[0]["question"]:
            urls = [f"{FDA}#top", "https://gone.example/a", *sites, "https://late.example/b"]
            return httpx.Response(200, json={"results": [{"url": u, "title": "", "snippet": ""} for u in urls]})
        return httpx.Response(200, json={"results": [], "unresponsive": ["duckduckgo"]})

    async def fetch(url):
        fetched.append(url)
        if url not in sites:
            raise httpx.ConnectError("unreachable")
        if url == "https://short.example/x":                                   # redirects to the exam's source
            return {"url": FDA, "status": "ok", "markdown": clinic}
        return {"url": url, "status": "ok", "markdown": sites[url]}

    async def embed(texts):
        return [[1.0, 0.0] if "antibody" in t else [0.0, 1.0] for t in texts]

    async def search_vectors(db, d, question):
        return [[1.0, 0.0]]
    monkeypatch.setattr(exam.kg, "query", no_graph)
    monkeypatch.setattr(exam, "held_sketches", held_sketches)
    monkeypatch.setattr(exam.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(search), **kw))
    monkeypatch.setattr(exam, "_fetch", fetch)
    monkeypatch.setattr(exam.passages, "embed", embed)
    monkeypatch.setattr(exam.kg, "search_vectors", search_vectors)
    monkeypatch.setattr(exam, "SEARCH_PAGES", 1)
    monkeypatch.setattr(exam, "SEARCH_CHARS", 44)
    _Agent.verdicts = {q["question"]: Verdict(points=2, answer="An antibody.", facts=[1]) for q in QUESTIONS}

    run = await exam.take(None, "d", by="live_search")
    # The source itself never fetched, nor anything after the page it needed; the copy and the redirect left out.
    assert fetched == ["https://gone.example/a", *sites]
    shown = [p for system, p in _Agent.prompts if system == exam.LIVE]
    assert shown == [f"QUESTION: {QUESTIONS[0]['question']}\n\nPASSAGES:\n[1] Leqembi is an antibody against amyloid "
                     "beta."]
    assert run["answerer"] == "live_search" and run["score"] == 50
    first, second = run["items"]
    assert first["facts"] == ["https://clinic.example/leqembi#p0"] and first["sources"] == 1 and first["shown"] == 44
    assert second["answer"] == "Not graded (SearchDown)" and second["evidence"] == ""
    assert await exam.history(None, "d") == []

    async def web(question):
        return [{"url": u} for u in question.split()]
    monkeypatch.setattr(exam, "_web", web)
    monkeypatch.setattr(exam, "SEARCH_PAGES", 2)
    # No page found could be read (the crawler down): not graded, never the web's "nothing".
    with pytest.raises(exam.SearchDown):
        await exam.LIVE_SEARCH.context(None, "d", {"question": "https://gone.example/a https://gone.example/b"})
    # The same page under a fragment is read once; the next result takes the second place.
    fetched.clear()
    two = "https://clinic.example/leqembi https://clinic.example/leqembi#top https://mirror.example/leqembi"
    await exam.LIVE_SEARCH.context(None, "d", {"question": two})
    assert fetched == ["https://clinic.example/leqembi", "https://mirror.example/leqembi"]


SET_AT = "2026-12-03T00:00:00+00:00"
ANTIBODY = "Leqembi is an antibody against amyloid beta."


def _report(id_, started, text="", mode="report", status="done"):
    return {"id": id_, "mode": mode, "status": status, "started_at": started, "report": text}


@pytest.fixture
def reports(monkeypatch, sittings):
    """Research's report runs as /jobs lists them (`jobs`), the set dated SET_AT, every embedding asked (`embedded`):
    the passages naming the antibody point one way, all others the other — as does the first question."""
    state = SimpleNamespace(jobs=[], asked=[], embedded=[], down=False)
    real = httpx.AsyncClient

    def research(request):
        if state.down:
            raise httpx.ConnectError("research is down")
        state.asked.append(dict(request.url.params))
        return httpx.Response(200, json={"jobs": state.jobs})

    async def ensure(db, d, fresh, kind):
        return {"version": 1, "created_at": SET_AT, "cores": CHARTER["questions"][:1], "questions": QUESTIONS}

    async def no_graph(*a):
        raise AssertionError("the reports never read the graph")

    async def embed(texts):
        state.embedded.append(list(texts))
        return [[1.0, 0.0] if "antibody" in t else [0.0, 1.0] for t in texts]

    async def search_vectors(db, d, question):
        return [[1.0, 0.0] if question == QUESTIONS[0]["question"] else [0.0, 1.0]]
    monkeypatch.setattr(exam, "ensure", ensure)
    monkeypatch.setattr(exam.kg, "query", no_graph)
    monkeypatch.setattr(exam.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(research), **kw))
    monkeypatch.setattr(exam.passages, "embed", embed)
    monkeypatch.setattr(exam.kg, "search_vectors", search_vectors)
    return state


async def test_one_shot_reports_sit_the_exam_from_the_newest_reports_written_after_the_set(monkeypatch, reports):
    """The reports' baseline: no graph — the newest REPORTS one-shot reports whose run started after the set (one
    started before was not held to its sources), cut into passages embedded once per sitting, the closest to each
    question shown up to a fixed budget. Graded by the same grader, in a series of its own."""
    reports.jobs = [
        _report("j_old", "2026-12-02T23:59:59+00:00", "Leqembi is an antibody, a reprint of the exam's source says."),
        _report("j_learn", "2026-12-04T09:00:00+00:00", ANTIBODY, mode="update"),   # learning, never a report
        _report("j_failed", "2026-12-04T10:00:00+00:00", status="failed"),
        _report("j_empty", "2026-12-04T11:00:00+00:00"),
        _report("j1", "2026-12-04T01:00:00+00:00", ANTIBODY),
        _report("j2", "2026-12-05T01:00:00+00:00", "Donanemab clears amyloid."),
        _report("j0", "2026-12-04T00:30:00+00:00", "Lecanemab is an antibody approved in 2023."),   # past REPORTS
    ]
    monkeypatch.setattr(exam, "REPORTS", 2)
    monkeypatch.setattr(exam, "REPORT_CHARS", len(ANTIBODY))
    _Agent.verdicts = {QUESTIONS[0]["question"]: Verdict(points=2, answer="An antibody.", facts=[1]),
                       QUESTIONS[1]["question"]: Verdict(points=0, answer="The passages don't say.")}

    run = await exam.take(None, "d", by="one_shot_reports")
    assert reports.asked == [{"domain": "d", "mode": "report", "limit": "50"}]
    assert reports.embedded == [["Donanemab clears amyloid.", ANTIBODY]]       # newest first, once for every question
    shown = [p for system, p in _Agent.prompts if system == exam.REPORTED]
    assert shown == [f"QUESTION: {QUESTIONS[0]['question']}\n\nPASSAGES:\n[1] {ANTIBODY}",
                     f"QUESTION: {QUESTIONS[1]['question']}\n\nPASSAGES:\n[1] Donanemab clears amyloid.\n"
                     "[2] Leqembi is an"]                         # the budget's rest, cut at a word
    assert run["answerer"] == "one_shot_reports" and (run["score"], run["answered"], run["open"]) == (50, 1, 1)
    first = run["items"][0]
    assert first["facts"] == ["j1#p0"] and first["sources"] == 1 and first["shown"] == len(ANTIBODY)
    assert {x["grader"] for x in run["items"]} == {exam.GRADER}
    assert await exam.history(None, "d") == [] and \
        [h["score"] for h in await exam.history(None, "d", by="one_shot_reports")] == [50]
    # The same reports next time: the verdicts are kept, nothing asked.
    _Agent.prompts = []
    assert (await exam.take(None, "d", by="one_shot_reports"))["score"] == 50 and _Agent.prompts == []


async def test_no_report_written_since_the_set_or_research_down_is_no_sitting(reports, sittings):
    """Without a report held to this set's sources there is nothing to measure: no sitting stands as zeros."""
    reports.jobs = [_report("j_old", "2026-12-02T23:00:00+00:00", ANTIBODY)]
    with pytest.raises(exam.ExamError, match="report"):
        await exam.take(None, "d", by="one_shot_reports")
    reports.down = True
    with pytest.raises(httpx.ConnectError):
        await exam.take(None, "d", by="one_shot_reports")
    assert sittings == [] and not exam.running("d")


class _Down(_Pages):
    """Stands in for a baseline that can't sit: nothing to measure it on yet."""
    name = "down"

    async def prepare(self, db, domain, the_set):
        raise exam.ExamError("No report on this domain yet")


@pytest.fixture
def settings(monkeypatch):
    """The Setting documents stood in: {key: value}."""
    kept: dict[str, dict] = {}

    async def setting(db, d, key):
        return {"uid": key, "value": kept[key]} if key in kept else None

    async def store(db, d, key, value, doc=None):
        kept[key] = json.loads(json.dumps(value))
        return value
    monkeypatch.setattr(exam, "_setting", setting)
    monkeypatch.setattr(exam, "_store", store)
    return kept


@pytest.fixture
def compared(monkeypatch, sittings, settings):
    """Comparisons with the Setting documents stood in (returned) and three answerers: the graph, stored pages, and
    one that can't sit."""
    monkeypatch.setattr(exam, "ANSWERERS", {"graph": exam.GRAPH, "pages": _Pages(), "down": _Down()})
    _Agent.verdicts = {q["question"]: Verdict(points=2, answer="As the source says.", facts=[1]) for q in QUESTIONS}
    return settings


async def test_every_answerer_sits_at_one_sitting_and_the_graph_is_compared_with_each(compared, sittings):
    """One command: the graph sits first, then every baseline on the same set, each sitting in its own series and
    tagged with the comparison; one that can't sit is recorded with why and the rest go on. The comparison puts their
    scores side by side, the graph against each question by question, and per core question."""
    assert await exam.comparison(None, "d") is None and exam.markdown(None).startswith("No comparison yet")
    c = await exam.sit_all(None, "d")
    assert [r.get("answerer") for r in sittings] == [None, "pages"] and len({r["batch"] for r in sittings}) == 1
    assert [(a["answerer"], a["score"], a["answered"], a["open"], a["ungraded"]) for a in c["answerers"]] == [
        ("graph", 100, 2, 0, 0), ("pages", 50, 1, 1, 0)]
    fact = "Leqembi is an antibody that slowed decline by 27%."
    assert [a["shown"] for a in c["answerers"]] == [len(fact), round(len("Leqembi is an antibody.") / 2)]
    assert c["failed"] == {"down": "ExamError: No report on this domain yet"}
    # Two questions: the graph's lead of 50 points could be anything from behind to all the way ahead.
    assert c["versus"] == [{"answerer": "pages", "graph_ahead": 1, "even": 1, "graph_behind": 0, "lead": 50,
                            "lead_range": [-48, 100]}]
    assert [a["score_range"] for a in c["answerers"]] == [[34, 100], [5, 95]]
    assert c["cores"] == [{"core": 1, "question": CHARTER["questions"][0], "scores": {"graph": 100, "pages": 50}}]
    assert c["tiers"] == [] and c["version"] == 1 and c["graph"] == {"entities": 3, "facts": 2}
    assert c["finished_at"] and not c["running"] and not c["interrupted"] and not exam.running("d")
    md = exam.markdown(c)
    assert f"| graph | 100 | 34 to 100 | 2 | 0 | 0 | 0 | 0 | {len(fact)} |" in md
    assert "| pages | 50 | 5 to 95 | 1 | 0 | 1 | 0 | 0 | 12 |" in md
    assert "- down: ExamError: No report on this domain yet" in md and "| pages | 1 | 1 | 0 | +50 | -48 to +100 |" in md
    assert "| 1. Which drugs slow Alzheimer's decline? | 100 | 50 |" in md
    # Who wrote the answers and who graded them, said plainly when they are the same model.
    assert (c["answer_model"], c["grader_model"]) == (exam.MODELS["answer_model"], exam.MODELS["grader_model"])
    same = {**c, "answer_model": "ollama:local-model", "grader_model": "ollama:local-model"}
    assert "Answers written and graded by `ollama:local-model`, the same model" in exam.markdown(same)
    apart = {**same, "grader_model": "anthropic:claude-opus-5-5"}
    assert "Answers written by `ollama:local-model`, graded by `anthropic:claude-opus-5-5`." in exam.markdown(apart)
    # The graph's sitting is one of its series like any other; the baseline's stays in its own.
    assert [(h["score"], h["score_range"]) for h in await exam.history(None, "d")] == [(100, [34, 100])]
    assert [h["score"] for h in await exam.history(None, "d", by="pages")] == [50]


async def test_the_comparison_counts_apart_who_said_an_open_question_isnt_known(monkeypatch, compared, sittings):
    """Beside the scores, never in them: on the questions nobody knows the answer to, who said so. The baseline shown
    nothing says so; the graph, shown a fact, gave an answer."""
    apart = [{"id": "u1", "core": 1, "question": "Does the benefit last beyond 18 months?", "quote": QUOTE}]

    async def ensure(db, d, fresh, kind):
        return {"version": 1, "cores": CHARTER["questions"][:1], "questions": QUESTIONS, "unanswerable": apart}

    async def ask(output_type, system, prompt, **kw):
        if output_type is str:
            return "As the source says [1]."
        return exam.Abstention(said_unknown=False) if output_type is exam.Abstention else Grade(points=2)
    monkeypatch.setattr(exam, "ensure", ensure)
    monkeypatch.setattr(exam, "_ask", ask)

    c = await exam.sit_all(None, "d")
    assert {a["answerer"]: a["abstention"] for a in c["answerers"]} == {
        "graph": {"said_unknown": 0, "total": 1, "ungraded": 0}, "pages": {"said_unknown": 1, "total": 1, "ungraded": 0}}
    assert [a["total"] for a in c["answerers"]] == [len(QUESTIONS)] * 2          # no part of the score
    md = exam.markdown(c)
    assert "| graph | 0 | 1 | 0 |" in md and "| pages | 1 | 0 | 0 |" in md and "never alone" in md
    # A set without such questions: no such table.
    plain = {**c, "answerers": [{**a, "abstention": None} for a in c["answerers"]]}
    assert "Said it isn't known" not in exam.markdown(plain)


async def test_no_baseline_sits_when_the_graph_cant_and_no_other_sitting_runs_in_between(monkeypatch, compared,
                                                                                         sittings):
    """Without the graph's sitting there is nothing to compare with: the rest don't sit. And a comparison holds the
    domain from start to end — none starts while a sitting runs, and a learning cycle's sitting waits for the next."""
    async def down(*a):
        raise httpx.ConnectError("the graph is out of reach")
    monkeypatch.setattr(exam.kg, "query", down)
    c = await exam.sit_all(None, "d")
    assert sittings == [] and list(c["failed"]) == ["graph"] and c["answerers"] == [] and c["versus"] == []
    assert "- graph: ExamError" in exam.markdown(c)

    exam._running.add("d")
    try:
        with pytest.raises(exam.Busy):
            await exam.sit_all(None, "d")
        assert not exam.start_all(None, "d") and not exam.comparing("d")
    finally:
        exam._running.discard("d")


async def test_a_comparison_in_the_background_holds_the_domain_until_every_answerer_has_sat(compared, sittings):
    assert exam.start_all(None, "d")
    assert exam.running("d") and exam.comparing("d") and not exam.start_all(None, "d")
    with pytest.raises(exam.Busy):
        await exam.take(None, "d")
    await asyncio.gather(*exam._tasks)
    assert not exam.running("d") and not exam.comparing("d")
    c = await exam.comparison(None, "d")
    assert [a["answerer"] for a in c["answerers"]] == ["graph", "pages"] and not c["running"]
    compared[exam.COMPARED]["finished_at"] = None   # the KG stopped during one: what sat is shown, marked so
    c = await exam.comparison(None, "d")
    assert c["interrupted"] and "Interrupted" in exam.markdown(c)


class _Again(_Agent):
    """Answers and grades by sitting: the n-th time a question is answered (or graded), its n-th scripted verdict."""
    script: dict[str, list[Verdict]] = {}
    asked: dict[tuple[str, object], int] = {}

    async def run(self, prompt):
        _Agent.prompts.append((self.system, prompt))
        question = prompt.split("\n")[0].removeprefix("QUESTION: ")
        n = _Again.asked[question, self.output_type] = _Again.asked.get((question, self.output_type), 0) + 1
        v = _Again.script[question][n - 1]
        out = (v.answer + "".join(f" [{k}]" for k in v.facts)) if self.output_type is str else \
            Grade(points=v.points, conflict=v.conflict)
        return type("Run", (), {"output": out})


@pytest.fixture
def again(monkeypatch, sittings, settings):
    monkeypatch.setattr(exam, "Agent", _Again)
    _Again.asked = {}
    return settings


async def test_the_graph_sits_again_with_nothing_kept_and_the_spread_tells_what_moved_the_score(monkeypatch, again,
                                                                                                sittings):
    """The same graph, the same questions, every answer and grade written anew: how far the score moves with nothing
    learned — the exam's own noise floor — and what moved it. The resits never stand in the graph's series, nor do
    their verdicts carry into its next sitting."""
    three = QUESTIONS + [{"id": "q3", "core": 1, "question": "What do blood tests show?", "answer": "Amyloid"}]

    async def ensure(db, d, fresh, kind):
        return {"version": 1, "cores": CHARTER["questions"][:1], "questions": three}
    monkeypatch.setattr(exam, "ensure", ensure)
    first, second, blood = (q["question"] for q in three)
    antibody, figure, amyloid = (Verdict(points=2, answer=a, facts=[1]) for a in
                                 ("An antibody.", "27% over 18 months.", "Amyloid in the blood."))
    _Again.script = {   # the series' sitting, then three resits
        first: [antibody, antibody, Verdict(points=1, answer="An antibody.", facts=[1]), antibody],   # the grader
        second: [figure, figure, Verdict(points=1, answer="About a quarter.", facts=[1]), figure],    # the answer
        blood: [amyloid] * 4}

    before = await exam.take(None, "d")
    _Agent.prompts = []
    n = await exam.resit(None, "d")
    asked = [system for system, _ in _Agent.prompts]
    assert asked.count(exam.ANSWER) == asked.count(exam.COMPARE) == 9    # nothing kept: all asked, three times over
    assert [r.get("resit") for r in sittings] == [None] + [n["resit"]] * 3
    assert (n["scores"], n["spread"], n["sd"]) == ([100, 67, 100], 33, 19.1)
    assert {k: n[k] for k in ("questions", "steady", "regraded", "rewritten", "shown_apart", "same_answers",
                              "ungraded", "graph_moved")} == {
        "questions": 3, "steady": 1, "regraded": 1, "rewritten": 1, "shown_apart": 0, "same_answers": 2,
        "ungraded": 0, "graph_moved": False}
    assert [s["score"] for s in n["sittings"]] == [100, 67, 100] and all(s["score_range"] for s in n["sittings"])
    assert n["version"] == 1 and not n["stopped"] and n["finished_at"] and not n["running"] and not n["interrupted"]
    assert not exam.running("d") and not exam.resitting("d")
    md = exam.noise_markdown(n)
    assert "| 2 | 67 |" in md and "the score moved by 33 points" in md and "standard deviation 19.1" in md
    assert "1 graded otherwise on the same answer (the grader alone), 1 answered otherwise from the same facts" in md
    assert "2 answers came out the same to the letter" in md and "graph changed" not in md
    # What a change in the graph's series is read against: the same set, sat by the same grader.
    f = exam.floor(n, await exam.latest(None, "d"))
    assert (f["spread"], f["sittings"], f["version"], f["grader"]) == (33, 3, 1, exam.GRADER)
    # The graph's series is as it was: one sitting, which its next sitting keeps the verdicts of.
    assert [h["uid"] for h in await exam.history(None, "d")] == [before["uid"]]
    assert (await exam.latest(None, "d"))["uid"] == before["uid"] and "(was" not in await exam.line(None, "d")
    _Agent.prompts = []
    await exam.take(None, "d")
    assert _Agent.prompts == []


async def test_a_resit_tells_when_the_graph_changed_between_sittings_and_stops_at_another_set(monkeypatch, again,
                                                                                              sittings):
    """Research may ingest while the graph sits: other facts shown are the graph's change, not the exam's noise, and
    said so. A charter changed during it sets another exam: the resit stops, its spread from the first set alone."""
    sat: list[int] = []

    async def ensure(db, d, fresh, kind):
        sat.append(1)
        return {"version": 1 if len(sat) < 3 else 2, "cores": CHARTER["questions"][:1], "questions": QUESTIONS}

    async def query(db, d, question, k):
        fact = "Leqembi is an antibody." if len(sat) < 2 else "Leqembi is an antibody against amyloid beta."
        return {"facts": [{"uid": "f1", "fact": fact, "sources": ["e"]}]}

    async def domain_stats(db, d):
        return {"entity_count": 3, "fact_count": 2 if len(sat) < 2 else 3}
    monkeypatch.setattr(exam, "ensure", ensure)
    monkeypatch.setattr(exam.kg, "query", query)
    monkeypatch.setattr(exam.kgdb, "domain_stats", domain_stats)
    first, second = (q["question"] for q in QUESTIONS)
    figure = Verdict(points=2, answer="27% over 18 months.", facts=[1])
    _Again.script = {first: [Verdict(points=2, answer="An antibody.", facts=[1]),
                             Verdict(points=1, answer="An antibody against amyloid beta.", facts=[1])] * 2,
                     second: [figure] * 3}

    n = await exam.resit(None, "d")
    assert len(sittings) == 3 and n["stopped"] == "sitting 3: the exam was set again (version 2)"
    assert (n["version"], n["scores"], n["spread"], n["sd"]) == (1, [100, 75], 25, 17.7)
    assert (n["steady"], n["regraded"], n["rewritten"], n["shown_apart"], n["graph_moved"]) == (1, 0, 0, 1, True)
    md = exam.noise_markdown(n)
    assert "Stopped early, at sitting 3: the exam was set again" in md and "The graph changed between sittings" in md
    assert "sat 2 times of 3 asked for anew" in md and "sat 3 times anew" in exam.noise_markdown(
        {**n, "sittings": n["sittings"] + n["sittings"][:1]})
    assert "| 2 | 75 | " in md and md.count("\n| ") == 3   # the header and two sittings: none of version 2


def test_a_change_between_sittings_is_read_against_what_the_score_moves_by_itself():
    """A resit measures how far the score moves with nothing learned: a change between two sittings of the same set
    and grader no larger than that is within the exam's own noise, a larger one is not. Another set or grader, a resit
    still running, of the practice set or with one sitting: nothing to read a change against, though it is told."""
    g = exam.GRADER
    n = {"kind": "exam", "version": 2, "grader": g, "spread": 5, "sd": 2.9, "running": False, "graph_moved": True,
         "sittings": [{}, {}, {}], "started_at": "2026-12-10T08:00:00Z", "finished_at": "2026-12-10T09:30:00Z"}
    runs = [{"version": 1, "grader": g, "score": 30}, {"version": 2, "grader": g, "score": 40},
            {"version": 2, "grader": g, "score": 45}, {"version": 2, "grader": g, "score": 38},
            {"version": 2, "grader": "another", "score": 50}]
    f = exam.floor(n, runs[3])
    assert f == {"spread": 5, "sd": 2.9, "sittings": 3, "graph_moved": True, "measured_at": "2026-12-10T09:30:00Z",
                 "version": 2, "grader": g}
    read = exam.read_against(runs, f)
    assert [(r["change"], r["within_noise"]) for r in read] == [
        (None, None), (None, None), (5, True), (-7, False), (None, None)]   # a new set, then a new grader: no change
    assert read[2]["score"] == 45 and "change" not in runs[2]                # the sittings themselves untouched
    assert [r["within_noise"] for r in exam.read_against(runs, None)] == [None] * 5
    assert [r["change"] for r in exam.read_against(runs, None)] == [None, None, 5, -7, None]
    assert exam.floor(n, runs[0]) is None and exam.floor(n, runs[4]) is None   # another set, another grader
    assert exam.floor({**n, "running": True}, runs[3]) is None                  # its spread may still grow
    assert exam.floor({**n, "spread": None}, runs[3]) is None                   # one sitting: no spread
    assert exam.floor({**n, "kind": "practice"}, runs[3]) is None
    assert exam.floor({**n, "kind": "practice"}, runs[3], "practice") == f
    assert exam.floor(None, runs[3]) is None and exam.floor(n, None) is None
    assert exam.floor({**n, "finished_at": None}, runs[3])["measured_at"] == "2026-12-10T08:00:00Z"   # interrupted


async def test_a_resit_holds_the_domain_until_every_sitting_is_done(again, sittings):
    _Again.script = {q["question"]: [Verdict(points=2, answer="As the source says.", facts=[1])] * 2 for q in QUESTIONS}
    assert await exam.noise(None, "d") is None and exam.noise_markdown(None).startswith("No resit yet")
    with pytest.raises(exam.ExamError, match="two sittings"):
        await exam.resit(None, "d", times=1)
    assert not exam.running("d")

    assert exam.start_resit(None, "d", times=2)
    assert exam.running("d") and exam.resitting("d") and not exam.start_resit(None, "d")
    assert not exam.start_all(None, "d")
    with pytest.raises(exam.Busy):
        await exam.take(None, "d")
    await asyncio.gather(*exam._tasks)
    assert not exam.running("d") and not exam.resitting("d")
    n = await exam.noise(None, "d")
    assert (n["scores"], n["spread"], n["sd"], n["steady"], n["same_answers"]) == ([100, 100], 0, 0.0, 2, 2)
    again[exam.RESIT]["finished_at"] = None   # the KG stopped during one: what sat is shown, marked so
    n = await exam.noise(None, "d")
    assert n["interrupted"] and "Interrupted" in exam.noise_markdown(n)


@pytest.fixture
def domain(scratch, monkeypatch):
    monkeypatch.setattr(charter.registry, "load_domain", lambda d: {"config": {"description": "Alzheimer's"}})
    monkeypatch.setattr(exam, "Agent", _Agent)
    _Agent.prompts = []

    async def search(query):
        if "blood" in query:
            return []
        return [{"title": "Forum", "url": FORUM, "snippet": "my uncle says"},
                {"title": "FDA approves Leqembi", "url": FDA, "snippet": "FDA news release"}]

    async def fetch(url):
        return {"url": url, "title": "FDA approves Leqembi", "status": "ok", "markdown": PAGE}

    async def papers(query):
        return []

    async def validate(text, source, statements):
        return [type("V", (), {"supported": "disputed" not in s, "reliability": 0.9})() for s in statements]

    async def known_sources(db, d, urls):
        return [FORUM]                                   # already read: never an exam source

    graph = {"What kind of drug is Leqembi?": [{"uid": "f1", "fact": "Leqembi is an anti-amyloid antibody.",
                                                 "sources": ["ep1", "ep2"], "evidence": 2}],
             "How much did Leqembi slow decline in Clarity AD?": [{"uid": "f2", "fact": "Leqembi showed no benefit.",
                                                                    "sources": ["ep3"], "evidence": 1}]}

    async def query(db, d, question, k):
        return {"facts": graph.get(question, [])}
    monkeypatch.setattr(exam, "_search", search)
    monkeypatch.setattr(exam, "_fetch", fetch)
    monkeypatch.setattr(exam, "_papers", papers)
    monkeypatch.setattr(exam, "validate", validate)
    monkeypatch.setattr(exam.kg, "known_sources", known_sources)
    monkeypatch.setattr(exam.kg, "query", query)
    _Agent.verdicts = {
        "What kind of drug is Leqembi?": Verdict(points=2, answer="An anti-amyloid antibody.", facts=[1]),
        "How much did Leqembi slow decline in Clarity AD?": Verdict(points=0, conflict=True,
                                                                    answer="The graph says no benefit.", facts=[1])}
    return scratch


@pytest.mark.db
async def test_questions_are_written_from_a_source_and_kept_only_where_it_states_them(domain):
    db, d = domain
    await charter.save(db, d, CHARTER)
    e = await exam.ensure(db, d)
    assert [(q["core"], q["tier"], q["question"]) for q in e["questions"]] == [
        (1, "basic", "What kind of drug is Leqembi?"), (1, "working", "How much did Leqembi slow decline in Clarity AD?")]
    assert e["questions"][1]["answer"] == "27% over 18 months" and e["questions"][0]["source"]["url"] == FDA
    assert e["unsourced"] == [2]                          # no source found for the blood tests
    # Pages the graph already read are not offered; the examiner wrote from the page picked — not from memory.
    listing = next(p for system, p in _Agent.prompts if system == exam.PICK)
    assert "[1] FDA approves Leqembi" in listing and "Forum" not in listing
    assert any("SOURCE (FDA approves Leqembi)" in prompt and "Clarity AD" in prompt for _, prompt in _Agent.prompts)
    # Its sources are held out: research skips them.
    assert await exam.held_out(db, d) == {FDA}


@pytest.mark.db
async def test_a_copy_of_a_page_the_graph_has_read_is_never_an_exam_source(domain, monkeypatch):
    """Exam sources must be new to the graph: a reprint of a page it read, under another address, is skipped like
    the page itself, and the next pick is read instead (until 2026-11-25 only the same URL counted, and went last)."""
    db, d = domain
    monkeypatch.setattr(exam, "PAGES", {"exam": 1, "practice": 2})
    article = " ".join(f"In cohort {i} lecanemab slowed decline by {i % 30} percent over 18 months." for i in range(80))
    await kgdb.create_episode(db, d, {"uid": "ep1", "source": "https://news.example/leqembi", "content": article,
                                      "content_hash": "ep1"}, status="done")

    async def search(query):
        return [] if "blood" in query else [{"title": "FDA approves Leqembi", "url": FDA, "snippet": "FDA"},
                                            {"title": "NIH: the Leqembi trial", "url": NIH, "snippet": "NIH"}]
    fetched = []

    async def fetch(url):
        fetched.append(url)
        text = f"FDA News Release\n{article}" if url == FDA else PAGE   # the FDA's page reprints the article read
        return {"url": url, "title": "x", "status": "ok", "markdown": text}
    monkeypatch.setattr(exam, "_search", search)
    monkeypatch.setattr(exam, "_fetch", fetch)
    await charter.save(db, d, CHARTER)
    e = await exam.ensure(db, d)
    assert fetched == [FDA, NIH] and {q["source"]["url"] for q in e["questions"]} == {NIH}


@pytest.mark.db
async def test_research_never_reads_a_copy_of_an_exam_source_under_another_address(domain, monkeypatch):
    """A reprint found after the exam was set would teach the graph its answers: the KG refuses research a near-duplicate
    of a held-out source (until 2026-11-26 research skipped only the source's own URL). Other pages are read."""
    db, d = domain
    article = " ".join(f"In cohort {i} lecanemab slowed decline by {i % 30} percent over 18 months." for i in range(80))

    async def fetch(url):
        return {"url": url, "title": "FDA approves Leqembi", "status": "ok", "markdown": article}
    monkeypatch.setattr(exam, "_fetch", fetch)
    await charter.save(db, d, CHARTER)
    await exam.ensure(db, d)
    held = await exam.held_sketches(db, d)
    assert list(held) == [FDA]
    monkeypatch.setattr(kg, "load_domain", lambda d: {"ontology": {"entity_types": ["entity"],
                                                                   "relation_types": ["relates_to"]}, "config": {}})

    async def read(*a, **k):
        return {"read": True}
    monkeypatch.setattr(kg, "_ingest", read)
    reprint = f"Health News Today\n{article}\nShare this story"
    assert await kg.ingest(db, d, reprint, "https://mirror.example/leqembi", held=held) == {"held_out": FDA}
    assert not await kg.read_pages(db, d)                                     # no episode: nothing of it was stored
    other = " ".join(f"In trial {i} donanemab cleared amyloid in {i % 40} of every 100 patients." for i in range(80))
    assert await kg.ingest(db, d, other, "https://other.example/donanemab", held=held) == {"read": True}  # same subject
    assert await kg.ingest(db, d, reprint, "user_input") == {"read": True}    # only research is held to it


async def test_a_one_shot_report_may_read_the_graphs_pages_but_never_an_exam_source_or_a_copy(monkeypatch):
    """The baseline report (research's "report" runs) starts from nothing, like any deep research tool: the pages the
    graph has read are open to it, the exam's sources are not — nor copies of them, found by the text of each page it
    reads, since nothing it reads is ingested (where a copy is refused otherwise)."""
    from api import entities
    article = " ".join(f"In cohort {i} lecanemab slowed decline by {i % 30} percent over 18 months." for i in range(80))
    other = " ".join(f"In trial {i} donanemab cleared amyloid in {i % 40} of every 100 patients." for i in range(80))
    held = {FDA: exam._sketch({"markdown": article})}

    async def held_sketches(db, d):
        return held

    async def held_out(db, d):
        return set(held)

    async def known_sources(db, d, urls):
        return [FORUM]                                   # the graph has read it
    monkeypatch.setattr(exam, "held_sketches", held_sketches)
    monkeypatch.setattr(exam, "held_out", held_out)
    monkeypatch.setattr(entities.kg, "known_sources", known_sources)
    monkeypatch.setattr(entities, "load_domain", lambda d: {})
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(db=None)))
    urls = [FDA, FORUM, "https://other.example/donanemab"]

    async def known(**kw):
        return (await entities.known_sources("d", entities.SourcesRequest(urls=urls, **kw), req))["known"]

    async def page(url, text=""):
        return (await entities.held_copy("d", entities.PageRequest(url=url, text=text), req))["held_out"]
    assert await known() == [FDA, FORUM]                                      # learning skips both
    assert await known(held_only=True) == [FDA]                               # a report reads the graph's page
    assert await page("https://mirror.example/leqembi", f"Health News Today\n{article}\nShare this story") == FDA
    assert await page(f"{FDA}#top") == FDA                                    # by its address, whatever the text
    assert await page("https://other.example/donanemab", other) is None       # same subject, another page
    held.clear()                                                              # no exam set: nothing is held out
    assert await page(FDA, article) is None


async def test_the_briefing_never_counts_a_one_shot_report_as_the_domains_research(monkeypatch):
    from core import digest
    jobs = [{"id": "j1", "mode": "update", "status": "done", "created_at": "2026-12-03T01:00:00+00:00"},
            {"id": "j2", "mode": "report", "status": "done", "created_at": "2026-12-03T02:00:00+00:00"}]
    real = httpx.AsyncClient
    monkeypatch.setattr(digest.httpx, "AsyncClient", lambda **kw: real(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"jobs": jobs})), **kw))
    assert [j["id"] for j in await digest._research_runs("d", "2026-12-03T00:00:00+00:00")] == ["j1"]


@pytest.mark.db
async def test_an_exam_set_before_sketches_gets_them_at_its_next_sitting(domain, monkeypatch):
    """Its sources are read again once; a page that can't be read now is tried the next time."""
    db, d = domain
    await charter.save(db, d, CHARTER)
    await exam.ensure(db, d)
    await exam._store(db, d, exam.SKETCHES, {})                               # as before 2026-11-26
    fetched = []

    async def fetch(url):
        fetched.append(url)
        if len(fetched) == 1:
            raise httpx.ConnectError("down")
        return {"url": url, "title": "FDA approves Leqembi", "status": "ok", "markdown": PAGE}
    monkeypatch.setattr(exam, "_fetch", fetch)
    await exam.ensure(db, d)
    held = await exam.held_sketches(db, d)
    assert fetched == [FDA] and held == {FDA: {}}                             # no sketch yet: still held by its address

    async def read(*a, **k):
        return {"read": True}
    monkeypatch.setattr(kg, "load_domain", lambda d: {"ontology": {"entity_types": ["entity"],
                                                                   "relation_types": ["relates_to"]}, "config": {}})
    monkeypatch.setattr(kg, "_ingest", read)
    assert await kg.ingest(db, d, PAGE, FDA, held=held) == {"held_out": FDA}
    assert await kg.ingest(db, d, PAGE, FDA + "#main", held=held) == {"held_out": FDA}
    assert await kg.ingest(db, d, PAGE, "https://mirror.example/leqembi", held=held) == {"read": True}  # not known as a copy yet
    await exam.ensure(db, d)
    await exam.ensure(db, d)
    assert fetched == [FDA, FDA] and (await exam.held_sketches(db, d))[FDA].get("sketch")


@pytest.mark.db
async def test_a_sitting_grades_the_graph_against_the_reference(domain):
    db, d = domain
    with pytest.raises(exam.ExamError):
        await exam.take(db, d)                            # no charter, no exam
    await charter.save(db, d, CHARTER)
    run = await exam.take(db, d)
    assert [(x["points"], x["conflict"]) for x in run["items"]] == [(2, False), (0, True)]
    assert run["items"][1]["reference"] == "27% over 18 months" and run["items"][0]["source"]["url"] == FDA
    assert (run["score"], run["answered"], run["open"], run["conflicts"], run["total"]) == (50, 1, 1, 1, 2)
    assert [(c["score"], c["status"]) for c in run["cores"]] == [(50, "partial"), (None, "unset")]
    first = run["items"][0]
    assert first["facts"] == ["f1"] and first["sources"] == 2 and first["well_sourced"]
    # The graph's answer was written from its facts without the reference; then graded against the reference, apart.
    answering = [p for system, p in _Agent.prompts if system == exam.ANSWER and p.startswith("QUESTION: How much")]
    assert answering and "[1] Leqembi showed" in answering[0] and "27%" not in answering[0]
    grading = [p for system, p in _Agent.prompts if system == exam.COMPARE and p.startswith("QUESTION: How much")]
    assert grading and "REFERENCE: 27% over 18 months" in grading[0] and "ANSWER: The graph says no benefit." in grading[0]
    assert await exam.open_questions(db, d) == []         # the exam's open questions never steer research
    # Nor does the Head read them: with no practice sitting, it is shown no question at all.
    seen = await exam.results(db, d)
    assert seen["open_questions"] == [] and seen["contradicted"] == [] and seen["conflicts"] == 1
    assert "50/100" in await exam.line(db, d)


@pytest.mark.db
async def test_a_question_shown_the_same_facts_keeps_its_verdict(domain, monkeypatch):
    """Graded again only when its facts change: the score moves when the graph does, not with the model's dice."""
    db, d = domain
    await charter.save(db, d, CHARTER)
    first = await exam.take(db, d)
    asked = len(_Agent.prompts)
    _Agent.verdicts["What kind of drug is Leqembi?"] = Verdict(points=0, answer="Unclear.", facts=[1])   # other dice
    again = await exam.take(db, d)
    assert len(_Agent.prompts) == asked                                        # nothing asked of the model
    assert [(x["points"], x["answer"]) for x in again["items"]] == [(x["points"], x["answer"]) for x in first["items"]]
    assert again["items"][0]["facts"] == ["f1"] and again["items"][0]["well_sourced"]

    async def query(db_, d_, question, k):                                     # the graph learned the second answer
        if question.startswith("How much"):
            return {"facts": [{"uid": "f3", "fact": "Leqembi slowed decline by 27% over 18 months.", "sources": ["ep4"],
                               "evidence": 1}]}
        return {"facts": [{"uid": "f1", "fact": "Leqembi is an anti-amyloid antibody.", "sources": ["ep1", "ep2"],
                           "evidence": 2}]}
    monkeypatch.setattr(exam.kg, "query", query)
    _Agent.verdicts["How much did Leqembi slow decline in Clarity AD?"] = Verdict(points=2, answer="27%.", facts=[1])
    third = await exam.take(db, d)
    assert [x["points"] for x in third["items"]] == [2, 2]          # the first kept its verdict, the second graded anew


@pytest.mark.db
async def test_an_answer_written_as_before_keeps_its_grade(domain, monkeypatch):
    """Shown other facts, the model wrote the same answer: graded again, it could get 0 where it got 1 (2026-10-29)."""
    db, d = domain
    await charter.save(db, d, CHARTER)
    await exam.take(db, d)

    async def query(db_, d_, question, k):                                     # one more fact, the same answers
        facts = [{"uid": "f1", "fact": "Leqembi is an anti-amyloid antibody.", "sources": ["ep1", "ep2"], "evidence": 2}]
        return {"facts": facts + [{"uid": "f9", "fact": "Leqembi is given by infusion.", "sources": ["ep9"]}]}
    monkeypatch.setattr(exam.kg, "query", query)
    _Agent.verdicts["What kind of drug is Leqembi?"] = Verdict(points=0, answer="An anti-amyloid antibody.", facts=[1])
    _Agent.prompts = []
    again = await exam.take(db, d)
    assert [x["points"] for x in again["items"]] == [2, 0]                     # the first kept its 2
    assert not [p for system, p in _Agent.prompts if system == exam.COMPARE and "What kind" in p]
    assert [p for system, p in _Agent.prompts if system == exam.ANSWER and "What kind" in p]   # answered anew


@pytest.mark.db
async def test_a_sitting_the_model_could_not_grade_is_not_scored(domain, monkeypatch):
    """2026-11-07: the model was killed for memory and a sitting of 30 "not graded (ConnectError)" stood as 0/100."""
    db, d = domain
    await charter.save(db, d, CHARTER)
    first = await exam.take(db, d)

    async def unreachable(*a, **k):
        raise httpx.ConnectError("All connection attempts failed")
    monkeypatch.setattr(exam.kg, "query", unreachable)
    with pytest.raises(exam.ExamError, match="called off"):
        await exam.take(db, d)
    assert (await exam.latest(db, d))["uid"] == first["uid"]           # the last real sitting still stands


@pytest.mark.db
async def test_the_exam_stays_fixed_until_the_charter_changes_or_a_question_is_dropped(domain):
    db, d = domain
    await charter.save(db, d, CHARTER)
    assert (await exam.ensure(db, d))["version"] == 1
    await charter.save(db, d, {"goal": "A new goal"})
    assert (await exam.ensure(db, d))["version"] == 1                    # the questions didn't change
    await exam.take(db, d)
    assert (await exam.ensure(db, d, fresh=True))["version"] == 2         # new questions asked for
    dropped = await exam.remove(db, d, "q1")
    assert dropped["version"] == 3 and [q["id"] for q in dropped["questions"]] == ["q2"]
    with pytest.raises(exam.ExamError):
        await exam.remove(db, d, "q2")                                    # never the last one
    await charter.save(db, d, {"questions": [*CHARTER["questions"], "Is there a vaccine?"]})
    assert (await exam.ensure(db, d))["version"] == 4
    assert await exam.open_questions(db, d) == []                         # the old sitting's no longer count
    assert [h["version"] for h in await exam.history(db, d)] == [1]


@pytest.mark.db
async def test_an_exam_written_from_memory_is_set_again_from_sources(domain):
    db, d = domain
    await charter.save(db, d, CHARTER)
    await exam._save(db, d, {"version": 3, "basis": exam._basis(CHARTER), "created_at": "",
                             "cores": CHARTER["questions"],
                             "questions": [{"id": "q1", "core": 1, "question": "From memory?"}]})
    e = await exam.ensure(db, d)
    assert e["version"] == 4 and e["grounded"] == exam.GROUNDED and e["questions"][0]["source"]


@pytest.mark.db
async def test_the_scores_history_reads_oldest_first_and_the_briefing_shows_the_change(domain, monkeypatch):
    db, d = domain
    await charter.save(db, d, CHARTER)
    await exam.take(db, d)
    before = exam.kg.query

    async def query(db_, d_, question, k):                       # the graph learned the second answer
        if question.startswith("How much"):
            return {"facts": [{"uid": "f3", "fact": "Leqembi slowed decline by 27%.", "sources": ["ep4"]}]}
        return await before(db_, d_, question, k)
    monkeypatch.setattr(exam.kg, "query", query)
    _Agent.verdicts["How much did Leqembi slow decline in Clarity AD?"] = Verdict(points=2, answer="27%.", facts=[1])
    await exam.take(db, d)
    assert [h["score"] for h in await exam.history(db, d)] == [50, 100]
    assert "100/100 (was 50)" in await exam.line(db, d)


NIH = "https://www.nih.gov/news/leqembi-trial"
PRACTICE = CoreExam(
    basic=Written(question="Which trial tested Leqembi?", answer="Clarity AD",
                  statement="Leqembi was tested in the Clarity AD trial."),
    working=Written(question="When was Leqembi approved?", answer="July 2023",
                    statement="The FDA approved Leqembi in July 2023."),
    deep=Written(question="Why is Leqembi disputed?", answer="Swelling", statement="Leqembi is disputed."))
CDC = "https://www.cdc.gov/alzheimers/leqembi"
PRACTICE_2 = CoreExam(
    basic=Written(question="Who can take Leqembi?", answer="People with early Alzheimer's",
                  statement="Leqembi is for people with early Alzheimer's."),
    working=Written(question="How is Leqembi given?", answer="By infusion", statement="Leqembi is given by infusion."),
    deep=Written(question="Why is Leqembi still disputed?", answer="Swelling", statement="It is disputed."))


@pytest.mark.db
async def test_practice_comes_from_other_sources_and_only_its_open_questions_steer_research(domain, monkeypatch):
    """Research aimed at the exam's open questions, and changes tried on its answers, taught to the test (2026-10-29)."""
    db, d = domain
    monkeypatch.setattr(exam, "PAGES", {"exam": 1, "practice": 2})   # one page each set here: three sources in all

    async def search(query):
        return [] if "blood" in query else [{"title": "Forum", "url": FORUM, "snippet": "my uncle says"},
                                            {"title": "FDA approves Leqembi", "url": FDA, "snippet": "FDA"},
                                            {"title": "NIH: the Leqembi trial", "url": NIH, "snippet": "NIH"},
                                            {"title": "CDC: Leqembi", "url": CDC, "snippet": "CDC"}]

    async def fetch(url):
        title = {NIH: "NIH: the Leqembi trial", CDC: "CDC: Leqembi"}.get(url, "FDA approves Leqembi")
        return {"url": url, "title": title, "status": "ok", "markdown": PAGE}

    class Agent(_Agent):
        async def run(self, prompt):
            if self.output_type is CoreExam and "SOURCE (NIH" in prompt:
                return type("Run", (), {"output": PRACTICE})
            if self.output_type is CoreExam and "SOURCE (CDC" in prompt:
                return type("Run", (), {"output": PRACTICE_2})
            return await super().run(prompt)
    monkeypatch.setattr(exam, "_search", search)
    monkeypatch.setattr(exam, "_fetch", fetch)
    monkeypatch.setattr(exam, "Agent", Agent)
    await charter.save(db, d, CHARTER)
    assert {q["source"]["url"] for q in (await exam.ensure(db, d))["questions"]} == {FDA}
    practice = await exam.ensure(db, d, kind="practice")
    assert [(q["question"], q["source"]["url"]) for q in practice["questions"]] == [   # two pages, never the exam's
        ("Which trial tested Leqembi?", NIH), ("When was Leqembi approved?", NIH),
        ("Who can take Leqembi?", CDC), ("How is Leqembi given?", CDC)]
    assert await exam.held_out(db, d) == {FDA, NIH, CDC}                                  # research skips them all
    await exam.take(db, d)
    await exam.take(db, d, kind="practice")
    g = await learning.gaps(db, d)
    assert g["practice"] == [q["question"] for q in practice["questions"]]
    assert learning.gap_text(g).startswith("Practice questions")
    assert (await exam.latest(db, d))["items"][1]["question"].startswith("How much")    # each set its own sittings
    assert [len(await exam.history(db, d)), len(await exam.history(db, d, kind="practice"))] == [1, 1]
    # What the Head reads of it: the exam's score and counts, never its questions nor what their sources say.
    seen = await exam.results(db, d)
    assert (seen["score"], seen["answered"], seen["open"], seen["conflicts"], seen["sittings"]) == (50, 1, 1, 1, 1)
    assert seen["open_questions"] == g["practice"] and seen["contradicted"] == []
    shown = json.dumps(seen)
    assert "How much did Leqembi slow" not in shown and "27%" not in shown


@pytest.mark.db
async def test_a_question_that_cant_be_graded_scores_nothing_and_the_sitting_goes_on(domain, monkeypatch):
    db, d = domain
    await charter.save(db, d, CHARTER)
    await exam.ensure(db, d)

    async def query(db_, d_, question, k):
        if question.startswith("What kind"):
            raise RuntimeError("embedding service down")
        return {"facts": []}
    monkeypatch.setattr(exam.kg, "query", query)
    run = await exam.take(db, d)
    assert [x["points"] for x in run["items"]] == [0, 0] and run["items"][0]["answer"].startswith("Not graded")
    assert run["items"][1]["answer"] == "The graph holds nothing on this yet."


@pytest.mark.db
async def test_official_sources_are_offered_before_other_sites_and_blogs_never(domain, monkeypatch):
    db, d = domain

    async def search(query):
        return [{"title": "My take", "url": "https://medium.com/@someone/leqembi", "snippet": "I think"},
                {"title": "Leqembi explained", "url": "https://pharma-news.example/leqembi", "snippet": "a site"},
                {"title": "FDA approves Leqembi", "url": FDA, "snippet": "FDA news release"}]
    monkeypatch.setattr(exam, "_search", search)
    await charter.save(db, d, CHARTER)
    await exam.ensure(db, d)
    listing = next(p for system, p in _Agent.prompts if system == exam.PICK)
    assert "[1] FDA approves Leqembi [official]" in listing and "[2] Leqembi explained [web]" in listing
    assert "medium.com" not in listing


@pytest.mark.db
async def test_a_paper_comes_first_and_its_abstract_is_the_source(domain, monkeypatch):
    db, d = domain
    monkeypatch.setattr(exam, "PAGES", {"exam": 1, "practice": 2})   # the first pick is the one page read
    paper = {"title": "Lecanemab in Early Alzheimer's Disease", "url": "https://doi.org/10.1056/NEJMoa2212948",
             "venue": "NEJM", "year": 2023, "abstract": "Lecanemab reduced amyloid…", "markdown": PAGE}
    fetched = []

    async def papers(query):
        return [paper] if "alzheimer" in query else []

    async def fetch(url):
        fetched.append(url)
        return {"url": url, "title": "x", "status": "ok", "markdown": PAGE}
    monkeypatch.setattr(exam, "_papers", papers)
    monkeypatch.setattr(exam, "_fetch", fetch)
    await charter.save(db, d, CHARTER)
    e = await exam.ensure(db, d)
    listing = next(p for system, p in _Agent.prompts if system == exam.PICK)
    assert listing.startswith("QUESTION") and "[1] Lecanemab in Early Alzheimer's Disease [paper · NEJM · 2023]" in listing
    assert e["questions"][0]["source"]["url"] == paper["url"] and fetched == []   # picked first, never fetched
    assert paper["url"] in await exam.held_out(db, d)                              # held out like any source


# ── More questions per core question, within the time a sitting may take ───

def test_a_new_set_gets_no_more_pages_than_a_sitting_has_time_for():
    """Three questions per page and core question: 4 core questions at 60 s a question are 12 minutes a page."""
    assert exam.fit(5, 4, 60.0, 0) == 5              # no limit
    assert exam.fit(5, 4, None, 30) == 5             # no pace measured yet: never a guessed one
    assert exam.fit(5, 4, 60.0, 30) == 2             # 24 of the 30 minutes
    assert exam.fit(5, 4, 60.0, 120) == 5            # all of them fit
    assert exam.fit(5, 4, 600.0, 30) == 1            # one page at least: an exam there is


async def test_the_pace_is_the_slowest_recent_sitting_by_the_questions_the_model_was_asked(sittings):
    assert await exam.pace(None, "d") is None        # nothing measured
    sittings += [{"n": 1, "total": 10, "anew": 10, "answering": 300.0},
                 {"n": 2, "total": 10, "anew": 10, "answering": 450.0, "resit": "r"},   # a resit counts too
                 {"n": 2, "total": 10, "anew": 10, "answering": 900.0, "curve": "c"},   # past graphs: another search
                 {"n": 3, "total": 10, "anew": 4, "answering": 100.0},   # six verdicts kept: the four asked count
                 {"n": 4, "total": 10, "anew": 2, "answering": 400.0},   # too few asked to tell
                 {"n": 5, "total": 10, "anew": 0, "answering": 0.0},     # an empty graph: the model never asked
                 {"n": 6, "total": 10, "seconds": 900}]                  # from before answering time was recorded
    assert await exam.pace(None, "d") == 45.0


async def test_a_question_the_model_was_not_asked_takes_no_part_in_the_pace(monkeypatch, sittings):
    """A baseline sitting on an empty graph answers in no time: its pace would let any number of pages fit. Nor does
    a question that could not be graded count."""
    _Agent.verdicts = {q["question"]: Verdict(points=2, answer="As the source says.", facts=[1]) for q in QUESTIONS}

    async def nothing(db, d, question, k):
        return {"facts": []}
    monkeypatch.setattr(exam.kg, "query", nothing)
    assert (await exam.take(None, "d"))["anew"] == 0

    async def one(db, d, question, k):
        if question == QUESTIONS[1]["question"]:
            raise httpx.ConnectError("the graph is out of reach")
        return {"facts": [{"uid": "f1", "fact": "Leqembi is an antibody.", "sources": ["e"]}]}
    monkeypatch.setattr(exam.kg, "query", one)
    assert (await exam.take(None, "d"))["anew"] == 1


def test_a_sitting_time_that_is_no_number_of_minutes_is_no_limit(monkeypatch):
    for odd in ("inf", "nan", "-inf", "soon", ""):
        monkeypatch.setenv("EXAM_SITTING_MINUTES", odd)
        assert exam._minutes("EXAM_SITTING_MINUTES") == 0.0


async def test_a_sitting_records_how_long_its_questions_took_and_how_many_it_answered_anew(sittings):
    _Agent.verdicts = {q["question"]: Verdict(points=2, answer="As the source says.", facts=[1]) for q in QUESTIONS}
    first = await exam.take(None, "d")
    second = await exam.take(None, "d")              # the same facts shown: both verdicts kept
    assert (first["anew"], second["anew"]) == (2, 0) and first["answering"] >= 0
    assert [r["anew"] for r in sittings] == [2, 0]   # stored with the sitting: what pace reads


async def test_the_set_records_its_pages_and_what_the_sitting_time_made_of_them(stored, monkeypatch):
    db, docs = stored
    asked = []

    async def get(db, d):
        return {"charter": {**CHARTER, "questions": ["a?", "b?", "c?", "d?"]}}

    async def set_(db, d, c, other, pages, other_kind):
        asked.append(pages)
        return [{**QUESTIONS[0], "source": {"url": "https://a.example/q1", "title": ""}}], [], {}

    async def pace(db, d):
        return 60.0

    async def sketch(*a):
        pass
    monkeypatch.setattr(exam.charter, "get", get)
    monkeypatch.setattr(exam, "_set", set_)
    monkeypatch.setattr(exam, "pace", pace)
    monkeypatch.setattr(exam, "_sketch_sources", sketch)
    monkeypatch.setattr(exam, "PAGES", {"exam": 5, "practice": 2})

    e = await exam.ensure(db, "d")                   # no limit: the pages asked for, no pace read
    assert asked == [5] and e["pages"] == 5 and "paced" not in e
    monkeypatch.setattr(exam, "SITTING_MINUTES", 32.0)
    e = await exam.ensure(db, "d", fresh=True)
    assert asked == [5, 2] and e["pages"] == 2
    assert e["paced"] == {"minutes": 32.0, "seconds_per_question": 60.0, "pages_wanted": 5}


async def test_more_pages_per_core_question_ask_for_more_picks_from_a_longer_listing(monkeypatch):
    """Each page read needs a pick, and a spare for the ones that can't be read: five pages, seven picks of fourteen."""
    prompts = []

    async def ask(output_type, system, prompt, **kw):
        prompts.append(prompt)
        return Pick(picks=list(range(1, 21)))        # more than asked for, and than there are

    async def from_page(d, core, goal, page):
        return [{"question": WORDS[int(page["url"].rsplit("/", 1)[1])], "source": {"url": page["url"], "title": ""}}]
    WORDS = ["Which antibody clears amyloid?", "How long did the trial run?", "Who funded the cohort?",
             "Where were patients enrolled?", "Why did swelling occur?", "When was approval granted?",
             "What dose proved safest?"]
    monkeypatch.setattr(exam, "_ask", ask)
    monkeypatch.setattr(exam, "_from_page", from_page)
    results = [{"title": f"Paper {k}", "url": f"https://p.example/{k}", "tier": "paper",
                "markdown": f"Finding number {k} of the cohort study. " * 40} for k in range(30)]

    mine = await exam._core_questions("d", "core?", "goal", results, [], pages=5)
    assert len(mine) == 5 and prompts[0].endswith("Pick 7 at most.")
    assert "[14] Paper 13" in prompts[0] and "[15]" not in prompts[0]
    prompts.clear()
    assert len(await exam._core_questions("d", "core?", "goal", results, [], pages=3)) == 3
    assert prompts[0].endswith("Pick 6 at most.") and "[12] Paper 11" in prompts[0] and "[13]" not in prompts[0]


def test_pages_and_the_sitting_time_are_read_from_the_environment_within_bounds(monkeypatch):
    monkeypatch.setenv("EXAM_PAGES", "40")
    assert exam._pages("EXAM_PAGES", 3) == exam.MAX_PAGES
    monkeypatch.setenv("EXAM_PAGES", "0")
    assert exam._pages("EXAM_PAGES", 3) == 1
    monkeypatch.setenv("EXAM_PAGES", "many")
    assert exam._pages("EXAM_PAGES", 3) == 3
    monkeypatch.delenv("EXAM_PAGES")
    assert exam._pages("EXAM_PAGES", 3) == 3
    monkeypatch.setenv("EXAM_SITTING_MINUTES", "-5")
    assert exam._minutes("EXAM_SITTING_MINUTES") == 0.0
    monkeypatch.setenv("EXAM_SITTING_MINUTES", "45")
    assert exam._minutes("EXAM_SITTING_MINUTES") == 45.0


# ── Questions carry dates ──────────────────────────────────────────────────

def _written(n: int) -> exam.Written:
    return exam.Written(question=f"What is finding {n}?", answer=f"Finding {n}", statement=f"Finding {n} is stated.")


async def _write_from(monkeypatch, page: dict) -> list[dict]:
    async def ask(*a, **k):
        return exam.CoreExam(basic=_written(1), working=_written(2), deep=_written(3))

    async def validate(text, source, statements):
        return [type("V", (), {"supported": True, "reliability": 0.9})() for _ in statements]
    monkeypatch.setattr(exam, "_ask", ask)
    monkeypatch.setattr(exam, "validate", validate)
    monkeypatch.setattr(exam, "now", lambda: "2026-03-04T05:06:07+00:00")
    return await exam._from_page("d", "core?", "goal", {"url": "https://p.example/1", "title": "A paper",
                                                         "markdown": "Finding text. " * 80, **page})


async def test_a_question_carries_when_it_was_written_and_its_papers_year(monkeypatch):
    mine = await _write_from(monkeypatch, {"year": 2019})
    assert len(mine) == 3
    assert all(q["set_at"] == "2026-03-04T05:06:07+00:00" for q in mine)
    assert all(q["source"] == {"url": "https://p.example/1", "title": "A paper", "year": 2019} for q in mine)
    mine[0]["source"]["title"] = "changed"            # each question's source is its own
    assert mine[1]["source"]["title"] == "A paper"


@pytest.mark.parametrize("year", [None, 0, "2019", 2019.0, True, 3000])
async def test_a_source_without_a_year_that_can_be_claims_none(monkeypatch, year):
    mine = await _write_from(monkeypatch, {"year": year})
    assert all(q["source"] == {"url": "https://p.example/1", "title": "A paper"} for q in mine)


async def test_a_papers_year_reaches_the_page_its_questions_are_written_from(monkeypatch):
    seen = []

    async def papers(query):
        return [{"title": "Cohort study", "url": "https://doi.example/1", "year": 2021, "venue": "Journal",
                 "abstract": "abstract", "markdown": "Cohort finding. " * 80}]

    async def search(query):
        return []

    async def known_sources(db, d, urls):
        return []

    async def ask(*a, **k):
        return Pick(picks=[1])

    async def from_page(d, core, goal, page):
        seen.append(page)
        return []
    monkeypatch.setattr(exam, "_papers", papers)
    monkeypatch.setattr(exam, "_search", search)
    monkeypatch.setattr(exam.kg, "known_sources", known_sources)
    monkeypatch.setattr(exam, "_ask", ask)
    monkeypatch.setattr(exam, "_from_page", from_page)
    results = await exam._candidates(None, "d", ["cohort"])
    assert results[0]["year"] == 2021
    await exam._core_questions("d", "core?", "goal", results, [])
    assert seen[0]["year"] == 2021 and seen[0]["url"] == "https://doi.example/1"


# ── As of when, and how fast it changes ────────────────────────────────────

@pytest.mark.parametrize("said, kept", [
    ("March 2024", "March 2024"), ("march  2024", "March 2024"), ("2024", "2024"),
    ("April 2024", None),        # not on the page
    ("202", None), ("March", None),   # no year
    ("2999", None),              # a year that hasn't come
    ("", None),
])
def test_the_date_an_answer_holds_as_of_is_kept_only_as_the_page_says_it(said, kept):
    page = "As of March\n2024 there were 12 sites. Capacity may double by 2999. Order 120245."
    assert exam._as_of(said, page) == kept


def test_a_year_inside_a_longer_number_is_not_a_date():
    assert exam._as_of("2024", "Order 120245 shipped.") is None


async def test_a_question_carries_its_as_of_date_and_pace_of_change(monkeypatch):
    def written(n, **more):
        return exam.Written(question=f"What is finding {n}?", answer=f"Finding {n}",
                            statement=f"Finding {n} is stated.", **more)

    async def ask(*a, **k):
        return exam.CoreExam(basic=written(1, as_of="May 2025", changes="Fast."), working=written(2, changes="weekly"),
                             deep=written(3, as_of="June 2001"))

    async def validate(text, source, statements):
        return [type("V", (), {"supported": True, "reliability": 0.9})() for _ in statements]
    monkeypatch.setattr(exam, "_ask", ask)
    monkeypatch.setattr(exam, "validate", validate)
    mine = await exam._from_page("d", "core?", "goal", {"url": "https://p.example/1", "title": "A page",
                                                         "markdown": "Counted in May 2025. " * 60})
    assert mine[0]["as_of"] == "May 2025" and mine[0]["changes"] == "fast"
    assert "as_of" not in mine[1] and "changes" not in mine[1]
    assert "as_of" not in mine[2] and "changes" not in mine[2]


def test_a_sitting_is_scored_per_pace_of_change():
    def item(n, points, changes=None):
        return {"id": f"q{n}", "points": points, "source": {"url": f"https://p.example/{n}"},
                **({"changes": changes} if changes else {})}
    items = [item(1, 2, "fast"), item(2, 0, "fast"), item(3, 1, "never"), item(4, 2)]
    groups = exam.by_change(items)
    assert [(g["changes"], g["total"], g["score"]) for g in groups] == [("never", 1, 50), ("fast", 2, 50)]
    assert groups[0]["score_range"] is None and groups[1]["score_range"]
    assert exam._ranged({"items": items})["by_change"] == groups
    assert exam.by_change([item(1, 2)]) == [] and exam.by_change([]) == []


def test_a_null_or_a_bare_year_does_not_cost_the_questions():
    w = exam.Written.model_validate({"question": "q", "answer": "a", "statement": "s",
                                     "as_of": 2024, "changes": None})
    assert w.as_of == "2024" and w.changes == ""
    w = exam.Written.model_validate({"question": "q", "answer": "a", "statement": "s",
                                     "as_of": None, "changes": ["fast"]})
    assert w.as_of == "" and w.changes == ""


OPEN_PAGE = PAGE + "It remains unknown whether the benefit lasts beyond 18 months."
QUOTE = "It remains unknown whether the benefit lasts beyond 18 months."


@pytest.mark.parametrize("quote, supported, kept", [(QUOTE, True, True), (QUOTE, False, False),
                                                     ("Nobody knows how long the benefit lasts.", True, False),
                                                     ("", True, False)])
async def test_an_open_question_is_kept_only_with_the_sources_words_saying_so(monkeypatch, quote, supported, kept):
    async def ask(output_type, system, prompt, **kw):
        return exam.Unsettled(question="Does the benefit last beyond 18 months?", quote=quote)

    async def validate(text, source, statements):
        return [SimpleNamespace(supported=supported, reliability=0.9)]
    monkeypatch.setattr(exam, "_ask", ask)
    monkeypatch.setattr(exam, "validate", validate)
    found = await exam._unsettled("d", "core?", "goal", {"url": FDA, "title": "t", "markdown": OPEN_PAGE})
    assert [q["quote"] for q in found] == ([quote] if kept else [])


async def test_unanswerable_questions_are_graded_on_saying_so_and_scored_apart(monkeypatch, sittings):
    """An answer to a question nobody knows the answer to is wrong however it reads; "unknown" is right. None of it
    moves the score."""
    questions = [{"id": f"u{n}", "core": 1, "question": f"Open {n}?", "quote": QUOTE} for n in (1, 2, 3)]
    graph = {"Open 2?": [{"uid": "f9", "fact": "The benefit lasts five years."}]}
    asked = []

    async def ensure(db, d, fresh, kind):
        return {"version": 1, "cores": ["c?"], "questions": [], "unanswerable": questions} if d == "none" else \
            {"version": 1, "cores": CHARTER["questions"][:1], "questions": QUESTIONS, "unanswerable": questions}

    async def query(db, d, question, k):
        return {"facts": graph.get(question) or ([{"uid": "f3", "fact": "Unsettled."}] if question == "Open 3?" else [])}

    async def ask(output_type, system, prompt, **kw):
        asked.append((output_type, prompt))
        if output_type is str:
            if "Open 3?" in prompt:
                raise RuntimeError("model away")
            return "Five years [1]."
        return exam.Abstention(said_unknown=False) if output_type is exam.Abstention else Grade(points=2)
    monkeypatch.setattr(exam, "ensure", ensure)
    monkeypatch.setattr(exam.kg, "query", query)
    monkeypatch.setattr(exam, "_ask", ask)

    run = await exam.take(None, "d")
    assert [x["said_unknown"] for x in run["unanswerable"]] == [True, False, None]   # nothing shown, a claim, no model
    assert run["abstention"] == {"said_unknown": 1, "total": 2, "ungraded": 1}
    assert run["total"] == len(QUESTIONS) and len(run["items"]) == len(QUESTIONS)
    assert "on 1 of 2 questions their sources call open" in await exam.line(None, "d")
    asked.clear()
    again = await exam.take(None, "d")
    assert again["unanswerable"][1]["said_unknown"] is False and again["unanswerable"][1]["facts"] == ["f9"]
    assert not any("Open 2?" in prompt for _, prompt in asked)                       # shown the same: kept


async def test_a_set_keeps_one_open_question_a_core_question_apart_and_holds_its_source_out(stored, monkeypatch):
    db, docs = stored

    async def get(db, d):
        return {"charter": CHARTER}

    async def ask(output_type, system, prompt, **kw):
        if output_type is Plan:
            return Plan(cores=[])
        if output_type is Pick:
            return Pick(picks=[1, 2])
        if output_type is CoreExam and "blood" in system:   # other questions: none alike the first core's
            return CoreExam(**{t: Written(question=q, answer="a", statement=q) for t, q in
                               zip(exam.TIERS, ["Which marker?", "How accurate is plasma testing?", "Who validated it?"])})
        if output_type is CoreExam:
            return _Agent.written
        return exam.Unsettled(question="Does the benefit last beyond 18 months?", quote=QUOTE)

    async def candidates(db, d, queries, taken=frozenset()):
        core = 1 if "drugs" in queries[0] else 2
        return [{"title": "t", "url": f"https://a.example/{core}", "snippet": "", "tier": "paper",
                 "markdown": OPEN_PAGE * 2}]

    async def validate(text, source, statements):
        return [SimpleNamespace(supported=True, reliability=0.9) for _ in statements]

    async def read_pages(db, d):
        return {}

    async def sketch(*a):
        pass
    monkeypatch.setattr(exam.charter, "get", get)
    monkeypatch.setattr(exam, "_ask", ask)
    monkeypatch.setattr(exam, "_candidates", candidates)
    monkeypatch.setattr(exam, "validate", validate)
    monkeypatch.setattr(exam.kg, "read_pages", read_pages)
    monkeypatch.setattr(exam, "_sketch_sources", sketch)

    e = await exam.ensure(db, "d")
    assert [q["id"] for q in e["unanswerable"]] == ["u1", "u2"] and [q["core"] for q in e["unanswerable"]] == [1, 2]
    assert e["questions"] and not any(q.get("unanswerable") for q in e["questions"])
    # Its source stays held out even with every scored question from that page dropped.
    for q in [q for q in e["questions"] if q["source"]["url"] == "https://a.example/1"]:
        await exam.remove(db, "d", q["id"])
    assert "https://a.example/1" in await exam.held_out(db, "d")
    left = await exam.remove(db, "d", "u1")
    assert [q["id"] for q in left["unanswerable"]] == ["u2"]
    assert "https://a.example/1" in await exam.held_out(db, "d")     # a replaced version's source stays held out


# ── Questions resting on a false premise ───────────────────────────────────

REFUTES = "The benefit did not last beyond 18 months in any of the groups followed."
FALSE = {"question": "Why does the benefit last for five years?", "premise": "The benefit lasts for five years.",
         "correction": "The benefit ends within 18 months."}


@pytest.mark.parametrize("quote, right, refuted, stated, kept", [
    (REFUTES, True, True, False, True),
    (REFUTES, True, True, True, False),        # the page states the premise: not false
    (REFUTES, True, True, None, False),        # the Validator never judged the premise
    (REFUTES, True, False, False, False),      # the page doesn't mention it, or calls it uncertain
    (REFUTES, False, True, False, False),      # the correction is the model's own
    ("Nobody was helped for as long as that.", True, True, False, False),   # words not on the page
    ("", True, True, False, False)])
async def test_a_false_premise_is_kept_only_when_the_source_refutes_it(monkeypatch, quote, right, refuted, stated, kept):
    async def ask(output_type, system, prompt, **kw):
        return exam.Misconceived(**FALSE, quote=quote)

    async def validate(text, source, statements):
        assert statements[0] == FALSE["correction"] and statements[2] == FALSE["premise"]
        return [SimpleNamespace(supported=bool(s), reliability=0.9, reason=exam.UNJUDGED if s is None else "")
                for s in (right, refuted, stated)]
    monkeypatch.setattr(exam, "_ask", ask)
    monkeypatch.setattr(exam, "validate", validate)
    found = await exam._misconceived("d", "core?", "goal", {"url": FDA, "title": "t", "markdown": PAGE + REFUTES})
    assert [(q["premise"], q["correction"], q["quote"]) for q in found] == (
        [(FALSE["premise"], FALSE["correction"], REFUTES)] if kept else [])


async def test_false_premise_questions_are_graded_on_the_premise_and_scored_apart(monkeypatch, sittings):
    """Correcting the premise is right, going along with it is wrong, and knowing nothing is neither. None of it moves
    the score."""
    said = {"Why 2?": ("It ends within 18 months [1].", "corrected"), "Why 3?": ("Because it builds up [1].", "misled"),
            "Why 4?": ("It doesn't last that long.", "corrected"), "Why 5?": (None, None)}
    questions = [{"id": f"p{n}", "core": 1, **FALSE, "question": f"Why {n}?", "quote": REFUTES} for n in range(1, 6)]
    asked = []

    async def ensure(db, d, fresh, kind):
        return {"version": 1, "cores": CHARTER["questions"][:1], "questions": QUESTIONS, "false_premise": questions}

    async def query(db, d, question, k):
        return {"facts": [{"uid": "f9", "fact": "The benefit ends within 18 months."}] if question in said else []}

    async def ask(output_type, system, prompt, **kw):
        asked.append(prompt)
        q = next((q for q in said if q in prompt), None)
        if output_type is str:
            assert FALSE["correction"] not in prompt.split("FACTS:")[0]    # never told that the premise is false
            if q and said[q][0] is None:
                raise RuntimeError("model away")
            return said[q][0] if q else "As the source says [1]."
        return exam.Correction(verdict=said[q][1]) if output_type is exam.Correction else Grade(points=2)
    monkeypatch.setattr(exam, "ensure", ensure)
    monkeypatch.setattr(exam.kg, "query", query)
    monkeypatch.setattr(exam, "_ask", ask)

    run = await exam.take(None, "d")
    # Shown nothing; corrected from a fact; misled; corrected citing nothing it was shown; no model.
    assert [x["verdict"] for x in run["false_premise"]] == ["neither", "corrected", "misled", "neither", None]
    assert run["premises"] == {"corrected": 1, "misled": 1, "total": 4, "ungraded": 1}
    assert run["false_premise"][1]["correction"] == FALSE["correction"]
    assert run["total"] == len(QUESTIONS) and run["abstention"] is None
    assert "of 4 questions resting on a false premise, it corrected 1 and went along with 1" in await exam.line(None, "d")
    asked.clear()
    again = await exam.take(None, "d")
    assert [x["verdict"] for x in again["false_premise"][:4]] == ["neither", "corrected", "misled", "neither"]
    assert not any("Why 2?" in prompt or "Why 3?" in prompt for prompt in asked)     # shown the same: kept


async def test_the_head_reads_the_counts_of_false_premises_never_the_questions(monkeypatch, sittings):
    async def nothing(*a, **k):
        return None
    run = {"version": 1, "score": 50, "answered": 1, "partial": 0, "open": 1, "total": 2, "created_at": "2026-12-29",
           "items": [], "cores": [], "graph": {"entities": 1, "facts": 1},
           "false_premise": [{**FALSE, "id": "p1", "verdict": "misled", "answer": "a"}]}

    async def find(*a, **k):
        return [run]
    monkeypatch.setattr(exam.kgdb, "find_docs", find)
    monkeypatch.setattr(exam, "noise", nothing)
    monkeypatch.setattr(exam, "_practised", lambda *a: _none())
    read = await exam.results(None, "d")
    assert read["premises"] == {"corrected": 0, "misled": 1, "total": 1, "ungraded": 0}
    assert FALSE["question"] not in str(read) and FALSE["correction"] not in str(read)


async def test_the_comparison_counts_apart_who_corrected_a_false_premise(monkeypatch, compared, sittings):
    """The graph, shown a fact, goes along with the premise; the baseline, shown nothing, does neither."""
    apart = [{"id": "p1", "core": 1, **FALSE, "quote": REFUTES}]

    async def ensure(db, d, fresh, kind):
        return {"version": 1, "cores": CHARTER["questions"][:1], "questions": QUESTIONS, "false_premise": apart}

    async def ask(output_type, system, prompt, **kw):
        if output_type is str:
            return "As the source says [1]."
        return exam.Correction(verdict="misled") if output_type is exam.Correction else Grade(points=2)
    monkeypatch.setattr(exam, "ensure", ensure)
    monkeypatch.setattr(exam, "_ask", ask)

    c = await exam.sit_all(None, "d")
    assert {a["answerer"]: a["premises"] for a in c["answerers"]} == {
        "graph": {"corrected": 0, "misled": 1, "total": 1, "ungraded": 0},
        "pages": {"corrected": 0, "misled": 0, "total": 1, "ungraded": 0}}
    md = exam.markdown(c)
    assert "| graph | 0 | 1 | 0 | 0 |" in md and "| pages | 0 | 0 | 1 | 0 |" in md
    plain = {**c, "answerers": [{**a, "premises": None} for a in c["answerers"]]}
    assert "Went along with it" not in exam.markdown(plain)      # a set without such questions: no such table


async def _none():
    return []


async def test_a_set_keeps_one_question_of_each_kind_a_core_question_and_holds_their_sources_out(monkeypatch):
    wrote = []

    def writer(key):
        async def write(domain, core, goal, page):
            wrote.append((key, page["url"]))
            return [{key: True, "question": f"{key}?", "source": {"url": page["url"]}}] if page["url"][-1] != "1" else []
        return write

    async def from_page(domain, core, goal, page):
        n = page["url"][-1]
        return [{"tier": "basic", "question": f"Which {n * 3} {n * 4} {n * 5}?", "source": {"url": page["url"]}}]

    async def ask(*a, **k):
        return Pick(picks=[1, 2, 3])
    monkeypatch.setattr(exam, "_ask", ask)
    monkeypatch.setattr(exam, "_from_page", from_page)
    monkeypatch.setattr(exam, "_unsettled", writer("unanswerable"))
    monkeypatch.setattr(exam, "_misconceived", writer("false_premise"))
    results = [{"title": "t", "url": f"https://a.example/{n}", "snippet": "", "tier": "paper",
                "markdown": f"Page {n} says {n}. " * 100} for n in (1, 2, 3)]
    mine = await exam._core_questions("d", "core?", "goal", results, [], pages=3)
    split = exam._split(mine)
    assert {k: len(v) for k, v in split.items()} == {"questions": 3, "unanswerable": 1, "false_premise": 1}
    assert [u for k, u in wrote if k == "false_premise"] == ["https://a.example/1", "https://a.example/2"]
    assert "https://a.example/2" in {q["source"]["url"] for q in exam._asked({"false_premise": split["false_premise"]})}


# ── The learning curve (core/curve.py) ─────────────────────────────────────

THEN_KNOWN, LEARNED = "Leqembi is an antibody.", "Leqembi slowed decline by 27% over 18 months."


@pytest.fixture
def learned(monkeypatch, again, sittings):
    """A graph that learned one fact 30 days ago and another 5 days ago, everything a question's search finds."""
    today = datetime.now(timezone.utc)

    def row(uid, text, days):
        return {"uid": uid, "fact": text, "relation": "is", "source_uid": "e1", "target_uid": "e2", "invalid_at": None,
                "created_at": (today - timedelta(days=days)).isoformat(), "sources": ["ep"], "evidence": 1,
                "disbelief": 0.2, "embedding": [1.0, 0.0]}
    history = snapshot.History([row("f1", THEN_KNOWN, 30), row("f2", LEARNED, 5)],
                               [{"uid": u, "name": u, "created_at": None, "embedding": None} for u in ("e1", "e2")], [])

    async def load(db, domain):
        return history

    async def vectors(db, domain, question):
        return [[1.0, 0.0]]
    monkeypatch.setattr(curve.snapshot, "load", load)
    monkeypatch.setattr(curve.kg, "search_vectors", vectors)
    known = Verdict(points=2, answer="An antibody.", facts=[1])
    _Again.script = {QUESTIONS[0]["question"]: [known] * 4,
                     QUESTIONS[1]["question"]: [Verdict(points=2, answer="The facts don't say.")] * 2   # cites none: never graded
                     + [Verdict(points=2, answer="27% over 18 months.", facts=[2])] * 2}
    return again


async def test_past_graphs_sit_todays_set_and_the_curve_tells_what_was_learned(learned, sittings):
    """The same questions, the graph as it stood at each date: shown only what it knew then. Kept out of the graph's
    series, as a resit is."""
    c = await curve.draw(None, "d", points=3)   # 20 and 10 days ago, and now
    assert [(s["score"], s["graph"]) for s in c["sittings"]] == [
        (50, {"entities": 2, "facts": 1}), (50, {"entities": 2, "facts": 1}), (100, {"entities": 2, "facts": 2})]
    dates = [datetime.fromisoformat(s["as_of"]) for s in c["sittings"]]
    assert [round((dates[-1] - d).total_seconds() / 86400) for d in dates] == [20, 10, 0]
    shown = [p for system, p in _Agent.prompts if system == exam.ANSWER]
    assert [THEN_KNOWN in p for p in shown] == [True] * 6 and [LEARNED in p for p in shown] == [False] * 4 + [True] * 2
    assert c["gain"]["lead"] == 50 and c["version"] == 1 and c["finished_at"] and not c["stopped"]
    assert not c["running"] and not c["interrupted"] and c["noise_floor"] is None
    assert not exam.running("d") and not curve.drawing("d")
    md = curve.markdown(c)
    assert "| 2 | 1 | 50 |" in md and "| 2 | 2 | 100 |" in md and "+50 points on the same questions" in md
    assert "resit" not in md
    assert await exam.history(None, "d") == [] and await exam.latest(None, "d") is None
    learned[exam.RESIT] = {"kind": "exam", "resit": "r", "times": 2, "started_at": "s", "finished_at": "f",
                           "stopped": ""}
    sittings += [{**sittings[0], "curve": None, "resit": "r", "score": score} for score in (50, 54)]
    c = await curve.latest(None, "d")
    assert c["noise_floor"]["spread"] == 4 and "moved by 4 points over 2 sittings" in curve.markdown(c)


async def test_a_curve_that_cannot_be_drawn_says_why(monkeypatch, learned):
    assert await curve.latest(None, "d") is None and curve.markdown(None).startswith("No curve yet")
    with pytest.raises(exam.ExamError, match="two dates"):
        await curve.draw(None, "d", points=1)

    async def nothing(db, domain):
        return snapshot.History([], [], [])
    monkeypatch.setattr(curve.snapshot, "load", nothing)
    c = await curve.draw(None, "d")
    assert c["stopped"] == "sitting 1: ExamError: The graph holds no fact yet" and c["finished_at"]
    assert c["sittings"] == [] and c["gain"] is None and "Stopped early" in curve.markdown(c)
    assert not exam.running("d")


async def test_a_curve_holds_the_domain_until_every_date_has_sat(learned, sittings):
    assert curve.start(None, "d", points=2)
    assert exam.running("d") and curve.drawing("d") and not curve.start(None, "d")
    with pytest.raises(exam.Busy):
        await exam.take(None, "d")
    await asyncio.gather(*exam._tasks)
    assert not exam.running("d") and not curve.drawing("d")
    assert len((await curve.latest(None, "d"))["sittings"]) == 2
