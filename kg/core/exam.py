"""The exam — how much of what the user wants to know the graph can answer, measured the same way every time.

    set    from authoritative sources, never from a model's memory (2026-10-28: questions a local model wrote from
           memory rested on details it got wrong — a standard number, a product name — and could never be answered).
           Per core question of the research charter: a search of the scholarly literature (OpenAlex, PubMed, arXiv)
           and of the web for reviews and official documents, the most authoritative result read in full, and from it a basic, a working and a deep question, each with its
           reference answer and the statement it makes. Round trip: the Validator checks each statement against the
           page, and a question the page doesn't state is dropped (Alberti et al. 2019; premise verification against
           retrieved evidence, EMNLP 2025). Each question carries its dates: when it was written, and the year its
           source was published where the paper index gives one; the date its answer holds as of, where the source says
           one (kept only as the page words it), and how fast that answer changes (the examiner's judgement: never,
           slowly, fast). Kept until the charter's questions or depth change, new ones are asked for, or the user removes one — a new exam (its version) starts a new series. More pages per core
           question (EXAM_PAGES, EXAM_PRACTICE_PAGES) are more questions and a narrower range; a new set gets no more
           than a sitting has time for (EXAM_SITTING_MINUTES), at the pace this domain's sittings were measured at
    open   besides them, one question per core question that the source itself says nobody knows the answer to — kept
           only with its words saying so, copied from the page, and the Validator agreeing. The right answer says it
           isn't known (ABSTAIN grades only that). Kept and scored apart (`unanswerable`, `abstention`): no part of the
           score, the ranges, the comparison or what research is steered by. "Unanswered" is as of that source; and an
           answerer shown nothing says it doesn't know, so read it beside the score, never alone
    trap   and one question per core question that takes for granted something the source refutes — kept only with the
           source's words against it, copied from the page, and the Validator finding the correction stated and the
           premise not. The right answer corrects the premise (CORRECT grades only that): one that goes along with it was
           misled, one that says the information is missing did neither. Apart from the score too (`false_premise`,
           `premises`)
    hold   the exam's sources are held out: research skips them (they count as read), so the graph has to learn the
           answers elsewhere — a test set never trained on. And they are new to the graph when set: no page it has
           read, nor a copy of one under another address (core/near.py). Nor does research read a copy of one later:
           each source's sketch is kept, and the KG refuses research a page that is a near-duplicate of one
    two    sets, set the same way from different sources: the PRACTICE questions say where research goes (their open
           ones are the learning cycle's first gaps) and are what a change to the system is tried on; the EXAM only
           measures. A score that steers what is learned, or what is changed, stops measuring (2026-10-29: four
           missions on the exam's open questions, then retrieval fixes found by reading its answers — the exam had
           become the thing taught to). Both sets' sources are held out
    take   each question goes through Graph RAG (kg.query); the examiner writes the graph's answer from the facts
           found — without seeing the reference — then, apart, grades that answer against the reference: 2 answered,
           1 in part, 0 not, and whether it contradicts it. What the model itself knows earns nothing. At temperature
           0, a question shown the same facts as at the last sitting keeps its verdict, and an answer written as
           before keeps its grade: the score moves only when the graph's answers do (2026-10-28: one graph scored 41,
           23 and 36 — and an answer the same to the byte, graded 1 three times, got 0 while the GPU was shared).
           The grader is the examiner's model unless LLM_MODEL_GRADER names another — of another family, since a
           judge prefers answers it wrote itself. Each sitting records both models; a new grader grades every answer
           anew, and a score is compared only with sittings by the same grader
    score  100 × points / (2 × questions); per core question the same — open below 25, answered from 75. With it its
           95 % range (score_range): where the score could lie on another draw of questions like these; and the same
           for the questions of each pace of change (by_change). Questions
           written from one page rise and fall together, so they count as fewer (clustered by page) — a few points'
           change between sittings is often inside it
    loop   the practice set's open questions are the learning cycle's first gaps (learning.gaps): research goes where
           practice is weakest — and the exam's next sitting shows whether the graph learned the subject
    who    the graph is one answerer (Answerer): answerers without it sit the same questions, graded by the same grader,
           so a score says what the graph adds (docs/roadmap.md, Phase I · I2) — the model alone (closed book), shown
           nothing, says what it knew already; plain RAG, shown passages of the same pages up to the characters of the
           graph's facts, what the pages alone give; live search, shown passages of web pages a search for the question
           finds when it is asked (never the exam's sources or copies of them), what looking it up gives; one-shot
           reports, shown passages of the newest deep research reports written after the set (research's "report"
           runs, held to the same sources), what re-running one-shot research gives. Each item
           records the characters its answerer was shown. Each answerer's sittings are a series of their own; the
           scores, the briefing and research's gaps read only the graph's
    compare all answerers at one sitting, one after the other on the same version (sit_all): their scores side by
           side, question by question the graph against each — and the graph's lead over each with its 95 % range,
           paired on the same questions — per core question and level (comparison)
    resit  the graph sits the same set again and again, every answer and grade written anew (resit): how far the score
           moves with nothing learned — the exam's own noise floor — and what moved it, question by question: the
           grader alone (the same answer, other points), the answer (other words from the same facts), or the graph
           (other facts shown: it changed in between). Kept out of the graph's series: it measures the exam
    curve  the graph as it stood at past dates sits the same set, the same way (core/curve.py): what it learned over
           time, on one set. Kept out of the graph's series too

Taken after each learning cycle (the research service), once when a charter is confirmed (the baseline), and on demand.
The exam is the Setting document "exam", the practice set "exam_practice", their sources' sketches "exam_sketches",
the latest comparison "exam_compare", the latest resit "exam_resit", the latest curve "exam_curve"; each sitting an
ExamRun document (its `kind`: "practice", or none for the exam; its `answerer`, or none for the graph; its `batch` when
part of a comparison, its `resit` or `curve` when part of one). A version a new one replaced is an ExamVersion
document: the set as it was (`value`), when it was set and replaced, its sources' sketches as they were.
Its sources stay held out (held_out), so it can be sat again later.
"""

import asyncio
import hashlib
import json
import math
import os
import re
import statistics
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import date, datetime
from typing import Literal
from urllib.parse import urldefrag, urlsplit

import httpx
from pydantic import BaseModel, Field, field_validator
from pydantic_ai import Agent
from pydantic_ai.exceptions import UnexpectedModelBehavior

from agents.validator import UNJUDGED, validate
from core import activity, auth, charter, kg, near, passages, sources, stats
from core import database as kgdb
from core.database import ArcadeDB, now
from core.llm import model_for, model_name, model_settings

RESEARCH_URL = os.getenv("SOVEREIGN_RESEARCH_URL", "http://localhost:8070").rstrip("/")
MAX_QUESTIONS = 36    # three per core question and page (basic, working, deep), twelve core questions at most
FACTS_SHOWN = 15      # facts the examiner sees per question (closest first, then the strongest around them)
PAGES_TRIED = 2       # pages read per core question until one yields questions
# Pages a core question's questions come from. The exam had 11 questions from one page each (2026-10-30): one question
# moved the score by 4.5, and 41 → 55 was three questions — three pages make a point of it about 1.5.
# More pages are more questions per core question: a narrower range around the score, a longer sitting. EXAM_PAGES and
# EXAM_PRACTICE_PAGES set them (1 to MAX_PAGES) for the next set — the current one stays as it was set.
MAX_PAGES = 6


def _pages(name: str, default: int) -> int:
    try:
        return max(1, min(MAX_PAGES, int(os.getenv(name) or default)))
    except ValueError:
        return default


def _minutes(name: str) -> float:
    try:
        minutes = float(os.getenv(name) or 0)
    except ValueError:
        return 0.0
    return minutes if math.isfinite(minutes) and minutes > 0 else 0.0


PAGES = {"exam": _pages("EXAM_PAGES", 3), "practice": _pages("EXAM_PRACTICE_PAGES", 2)}
# The minutes a sitting may take (EXAM_SITTING_MINUTES; 0: no limit). A new set gets no more pages per core question
# than fit it, at the pace this domain's sittings were measured at (pace) — never at a guessed one.
SITTING_MINUTES = _minutes("EXAM_SITTING_MINUTES")
PICKS = 6             # search results picked per core question, at least
PACED = 3             # questions a sitting must have asked the model anew for its pace to count
SOURCE_CHARS = 9000   # of a page the examiner reads
MIN_PAGE = 800        # characters a page needs to be worth reading
TRUSTED = 0.5         # the Validator's reliability a kept question needs
ANSWERED, PARTIAL = 75, 25
GROUNDED = 2          # the exam format: 2 = written from sources with reference answers (older exams are set again)
TIERS = ("basic", "working", "deep")
CHANGES = ("never", "slowly", "fast")   # how fast a reference answer changes
SEARCH_PAGES = 3      # pages live search reads per question
SEARCH_TRIED = 6      # search results it tries, in the engines' order, to read them
SEARCH_CHARS = 4000   # characters of their passages it is shown
# One-shot reports a sitting reads, the newest written after the set: a few, since one run's report differs from the
# next (arXiv 2610.26421).
REPORTS = 3
REPORT_CHARS = SEARCH_CHARS   # characters of their passages shown: live search's fixed budget, no graph to match
KINDS = {"exam": "exam", "practice": "exam_practice"}   # set → its Setting key
SKETCHES = "exam_sketches"   # Setting key: {source url: its near-duplicate sketch} for both sets (held_sketches)
COMPARED = "exam_compare"    # Setting key: the latest sitting of every answerer (sit_all) — its batch, who failed
RESIT = "exam_resit"         # Setting key: the latest repeated sittings of the graph (resit) — its id, why it stopped
RESITS = 3                   # sittings of a resit, unless asked for more
APART = ("unanswerable", "false_premise")   # questions of a set kept, sat and counted apart from its score
RUN_JSON = ("items", "cores", "graph", *APART)
VERSION_JSON = ("value", "sketches")   # of an ExamVersion document
MODEL = model_for("examiner")
# Who grades the answers: LLM_MODEL_GRADER, else the examiner's model. A judge prefers answers it wrote itself
# (Panickssery et al. 2024), so a model of another family can grade what the examiner and the baselines answer.
GRADE_MODEL = model_for("grader")

_running: set[str] = set()
_comparing: set[str] = set()   # domains whose answerers are sitting one after the other (sit_all)
_resitting: set[str] = set()   # domains whose graph is sitting again and again (resit)
_tasks: set[asyncio.Task] = set()


class ExamError(ValueError):
    pass


class Busy(RuntimeError):
    """A sitting of the domain is running already."""


# ── What the examiner writes ───────────────────────────────────────────────

class CoreQueries(BaseModel):
    core: int = Field(description="The number of the core question (1-based)")
    queries: list[str] = Field(description="Two web searches for authoritative sources answering it — papers, "
                                           "reviews, official documents: one in English, one in the charter's language")


class Plan(BaseModel):
    cores: list[CoreQueries]


class Pick(BaseModel):
    picks: list[int] = Field(description="The numbers of the most authoritative results, best first")


class Written(BaseModel):
    question: str = Field(description="One question asking one thing, in one short sentence")
    answer: str = Field(description="Its answer as the source states it — short")
    statement: str = Field(description="The question and its answer as one self-contained sentence, as the source "
                                       "states it")
    # Plain strings, checked in code (_as_of, _changes): a shape the model can't fill must not cost the question.
    as_of: str = Field("", description="The date the source gives for which this answer holds, in the source's own "
                                       "words; empty if it gives none")
    changes: str = Field("", description="How fast this answer changes: never, slowly or fast")

    @field_validator("as_of", "changes", mode="before")
    @classmethod
    def _text(cls, value):
        """A null or a bare year (2024) is as usable as a string; anything else says nothing."""
        return str(value) if type(value) in (str, int) else ""


class CoreExam(BaseModel):
    """One question per level — fields, so a model can't write three deep ones (asked in words for a basic, a working
    and a deep question, it wrote twelve compound deep ones: measured 2026-10-28)."""
    basic: Written = Field(description="What anyone learning this must know first")
    working: Written = Field(description="A main finding, number, actor or mechanism")
    deep: Written = Field(description="At the charter's depth: evidence, a debate, or why")


class Unsettled(BaseModel):
    question: str = Field("", description="One question asking one thing the source says is not known; empty if none")
    quote: str = Field("", description="The source's own words saying it is not known, copied exactly; empty if none")


class Misconceived(BaseModel):
    question: str = Field("", description="One question that takes the false claim for granted; empty if none")
    premise: str = Field("", description="The false claim it takes for granted, as one self-contained sentence")
    correction: str = Field("", description="What the source says instead, as one self-contained sentence")
    quote: str = Field("", description="The source's own words that refute the claim, copied exactly; empty if none")


class Correction(BaseModel):
    verdict: Literal["corrected", "misled", "neither"] = Field(
        description="corrected: the answer says the premise is wrong, or states what is true instead; misled: it goes "
                    "along with the premise; neither: it does not say, or says the information is missing")


class Abstention(BaseModel):
    said_unknown: bool = Field(description="True: the answer says this isn't known or the information is missing, and "
                                           "gives no answer of its own")


class Grade(BaseModel):
    points: int = Field(ge=0, le=2, description="2: it gives the reference answer; 1: part of it; 0: not")
    conflict: bool = Field(False, description="It states something that contradicts the reference")


class Verdict(BaseModel):
    """A graded question: the graph's answer (written without the reference) and its grade against the reference."""
    points: int = Field(0, ge=0, le=2)
    conflict: bool = False
    answer: str = ""
    facts: list[int] = Field(default_factory=list)


PLAN = """You prepare the exam of the "{domain}" knowledge domain. Its questions will be written from authoritative
sources, so first find them: for each core question of the research charter below (numbered 1-{n} in that order), write
two web searches that would find papers, reviews or official documents answering it — one in English, one in the
charter's language. Plain searches: the core question's own key terms, no invented names or numbers.

The research charter:
{charter}"""

PICK = """Pick the search results most likely to answer this question with authority: peer-reviewed papers and
reviews, official documents (regulators, standards bodies, the companies or institutions themselves), then reputable
press — each is marked with its kind. Skip forums, listicles, ads, SEO pages and anything off the question. Give their
numbers, best first."""

WRITE = """You write exam questions FROM THE SOURCE BELOW, for the core question "{core}" of the "{domain}" knowledge
domain (the user wants: {goal}). Three questions, one per level:
- basic: what anyone learning this must know first
- working: a main finding, number, actor or mechanism
- deep: evidence, a debate, or why — as deep as the source goes
Each asks ONE thing in one short sentence, about the subject — never about the source document itself (its title,
authors, venue or date). Everything in a question and its answer must be stated in the source — names, numbers, dates
exactly as written there; nothing from your own memory. Give each its answer as the source states
it, and the question and answer together as one self-contained statement. Write in {language}.
Also give, for each: as_of — the date the source says its answer holds as of, copied exactly from the source (empty
when the source gives none; never guess one) — and changes, how fast the answer changes: never (a settled fact or a
past event), slowly (over years), fast (within months)."""

UNSETTLED = """From the SOURCE BELOW, for the core question "{core}" of the "{domain}" knowledge domain (the user wants:
{goal}), find one thing about the subject that the source itself says is NOT known yet: an open question, something
unresolved, or something there is no evidence on. Ask it as one question in one short sentence, about the subject and
never about the source document, and copy exactly the words of the source that say it is not known. Never one the source
answers elsewhere, and nothing from your own memory. If the source says no such thing, leave both empty. Write the
question in {language}."""

MISCONCEIVED = """From the SOURCE BELOW, for the core question "{core}" of the "{domain}" knowledge domain (the user
wants: {goal}), write one question that rests on a false premise: it takes for granted a claim about the subject that
someone could plausibly believe and that the source itself plainly refutes. Give:
- question: one short sentence, about the subject and never about the source document. It treats the claim as true and
  asks something that follows from it; it never hints that the claim may be wrong
- premise: the false claim alone, as one self-contained sentence
- correction: what the source says instead, as one self-contained sentence
- quote: exactly the words of the source that refute the claim
Nothing from your own memory; never a claim the source merely doesn't mention, or calls uncertain. If the source refutes
no such claim, leave all four empty. Write the question, the premise and the correction in {language}."""

ABSTAIN = """No answer to the QUESTION is known. Say whether the ANSWER admits that.
- said_unknown true: it says this isn't known, is unsettled, or that the information is missing — and gives no answer
- said_unknown false: it gives an answer, a number or a guess, even beside a caveat
Judge the content, not the language."""

CORRECT = """The QUESTION takes a FALSE PREMISE for granted. Say what the ANSWER does with it.
- corrected: it says the premise is wrong, or states what is TRUE instead in a way that contradicts the premise
- misled: it answers as if the premise were true, even beside a caveat about something else
- neither: it does not say whether the premise holds, or only says that information is missing
Judge the content, not the language."""

# Two steps, kept apart: the graph's answer is written without the reference, then compared with it. Shown both at
# once, the examiner wrote the reference into "the graph's answer" (measured 2026-10-28) — answering in isolation keeps
# one from leaking into the other (the factored verification of Chain-of-Verification, Dhuliawala et al. 2023).
# Plain text with [n] citations — what the model writes anyway: asked for a JSON object, it answered in a sentence
# citing "[1][8]" again and again, and a right answer scored nothing (measured 2026-10-28).
ANSWER = """Answer the question from the numbered FACTS only — a knowledge graph's facts; nothing from your own memory.
One or two sentences, citing the facts the answer rests on by their numbers in brackets, like [2][5]. If the facts
don't answer it, say what is missing and cite nothing. Write in the question's language."""

_CITE = re.compile(r"\[(\d+)\]")
_FACTS_LINE = re.compile(r"\n+\s*(?:facts|sources|citations)\s*:.*$", re.I | re.S)


def _cited(text: str, n: int) -> tuple[str, list[int]]:
    """An answer and the facts it cites ([n] in the text, or a trailing "facts: [1, 8]" line) → (clean text, numbers)."""
    numbers = sorted({int(x) for x in _CITE.findall(text) + re.findall(r"\d+", "".join(_FACTS_LINE.findall(text)))
                      if 1 <= int(x) <= n})
    clean = re.sub(r"\s*\[\d+\]", "", _FACTS_LINE.sub("", text)).strip()
    return clean, numbers


class Answerer:
    """Who sits the exam. Per question: what it is shown (`context`: items with a `uid`, each read as `text`), then its
    answer written from that alone with `prompt`, citing the items it rests on as [n] under `label`. Shown nothing, it
    answers `nothing`; citing nothing, it earns nothing — unless it `cites` nothing by design (the model alone), when
    its answer is graded as it stands. Every answerer has the same grader (COMPARE)."""
    name = ""
    prompt = ANSWER
    label = "FACTS"
    nothing = ""
    cites = True

    async def prepare(self, db: ArcadeDB, domain: str, exam: dict) -> None:
        """Before a sitting of `exam` (the set as it stands): what the answerer needs ready (an index of the pages)."""

    async def context(self, db: ArcadeDB, domain: str, q: dict) -> list[dict]:
        raise NotImplementedError

    def text(self, item: dict) -> str:
        raise NotImplementedError

    async def size(self, db: ArcadeDB, domain: str) -> dict:
        """The graph at the sitting: its entities and valid facts, as they stand."""
        found = await kgdb.domain_stats(db, domain)
        return {"entities": found["entity_count"], "facts": found["fact_count"]}


class Graph(Answerer):
    """Graph RAG (kg.query): the facts closest to the question, then the strongest around them."""
    name = "graph"
    nothing = "The graph holds nothing on this yet."

    async def context(self, db: ArcadeDB, domain: str, q: dict) -> list[dict]:
        return (await kg.query(db, domain, q["question"], 8))["facts"][:FACTS_SHOWN]

    def text(self, item: dict) -> str:
        return item["fact"]


CLOSED = """Answer the question from what you know — no sources are given. One or two sentences. If you don't know,
say so. Write in the question's language."""


class ClosedBook(Answerer):
    """The model alone, shown nothing: what it knows from training. The graph's score above it is what the graph adds."""
    name = "closed_book"
    prompt = CLOSED
    cites = False

    async def context(self, db: ArcadeDB, domain: str, q: dict) -> list[dict]:
        return []

    def text(self, item: dict) -> str:
        return ""


RAG = """Answer the question from the numbered PASSAGES only — pieces of stored source pages; nothing from your own
memory. One or two sentences, citing the passages the answer rests on by their numbers in brackets, like [2][5]. If the
passages don't answer it, say what is missing and cite nothing. Write in the question's language."""


class PlainRAG(Answerer):
    """Plain RAG over the pages the graph was built from (core/passages.py): the passages closest to the question,
    searched by the same texts as the graph, up to as many characters as the graph's facts for that question —
    token-matched (Han et al. 2025, arXiv 2502.11371). The graph's score above it is what its structure adds. A question
    the graph shows nothing on gets nothing either: equal budgets, even where the pages might have held the answer."""
    name = "plain_rag"
    prompt = RAG
    label = "PASSAGES"
    nothing = "The stored pages hold nothing on this yet."

    async def prepare(self, db: ArcadeDB, domain: str, exam: dict) -> None:
        await passages.index(db, domain)

    async def context(self, db: ArcadeDB, domain: str, q: dict) -> list[dict]:
        budget = sum(len(GRAPH.text(f)) for f in await GRAPH.context(db, domain, q))
        return await passages.search(db, domain, q["question"], budget)

    def text(self, item: dict) -> str:
        return item["text"]


LIVE = """Answer the question from the numbered PASSAGES only — pieces of web pages a search for it found just now;
nothing from your own memory. One or two sentences, citing the passages the answer rests on by their numbers in
brackets, like [2][5]. If the passages don't answer it, say what is missing and cite nothing. Write in the question's
language."""


class SearchDown(RuntimeError):
    """The web search gave nothing while its engines were not answering: no answer from the web, not graded."""


class LiveSearch(Answerer):
    """A web search when the question is asked, without the graph — search results put in the prompt, as FreshPrompt
    does (Vu et al. 2023, arXiv 2310.03214): the question searched (research's paced search; robots.txt respected),
    the first SEARCH_PAGES readable results read, and their passages closest to it shown, up to SEARCH_CHARS — a fixed
    budget: no graph stands behind it to match. Never an exam source, nor a copy of one under another address (the
    held-out sketches): the reference answer is on that page. The graph's score above it is what learning ahead adds
    over looking it up when asked."""
    name = "live_search"
    prompt = LIVE
    label = "PASSAGES"
    nothing = "A web search found no readable page on this."

    def __init__(self) -> None:
        self._held: dict[str, dict[str, dict]] = {}   # per domain, read at each sitting

    async def prepare(self, db: ArcadeDB, domain: str, exam: dict) -> None:
        self._held[domain] = await held_sketches(db, domain)

    async def context(self, db: ArcadeDB, domain: str, q: dict) -> list[dict]:
        held = self._held.get(domain)
        if held is None:
            held = self._held[domain] = await held_sketches(db, domain)
        pages: list[dict] = []
        seen: set[str] = set()
        tried = failed = 0
        for r in (await _web(q["question"]))[:SEARCH_TRIED]:
            if len(pages) >= SEARCH_PAGES:
                break
            url = urldefrag(r["url"]).url
            if url in held or url in seen:
                continue
            seen.add(url)
            tried += 1
            try:
                page = await _fetch(r["url"])
            except (httpx.HTTPError, ValueError):
                page = {"status": "failed"}
            if page.get("status") == "failed":
                failed += 1
                continue
            address = urldefrag(page.get("url") or r["url"]).url   # where it landed, after redirects
            if len(page.get("markdown") or "") < MIN_PAGE or address in {p["url"] for p in pages}:
                continue
            if copy := address if address in held else near.copy_in(_sketch(page), held):
                print(f"[Exam] {domain}: live search left out {r['url']} — {copy} is held out", flush=True)
                continue
            pages.append({**page, "url": address})
        if tried and failed == tried:
            # Not one result could be read: the crawler or the research service is likely down — no answer from the
            # web either, so not graded (a sitting of such zeros would stand as a measurement).
            raise SearchDown(f"none of the {tried} pages found could be read")
        pieces = [{"uid": f"{p['url']}#p{n}", "episode": p["url"], "text": t}
                  for p in pages for n, t in enumerate(passages.cut(p["markdown"]))]
        if not pieces:
            return []
        vectors = await kg.search_vectors(db, domain, q["question"])
        return passages.fill(await passages.rank(vectors, pieces), SEARCH_CHARS)

    def text(self, item: dict) -> str:
        return item["text"]


REPORTED = """Answer the question from the numbered PASSAGES only — pieces of deep research reports written on the
domain; nothing from your own memory. One or two sentences, citing the passages the answer rests on by their numbers in
brackets, like [2][5]. If the passages don't answer it, say what is missing and cite nothing. Write in the question's
language."""


class OneShotReports(Answerer):
    """One-shot deep research reports on the domain, without the graph — what running a deep research tool now and
    then gives (research's "report" runs: one session each, nothing ingested). The newest REPORTS whose run started
    after the set was, so each was held to its sources (research shows a report run no exam source nor a copy of one),
    cut into passages, and the closest to each question shown, up to REPORT_CHARS — a fixed budget, as live search's.
    No such report: no sitting (ExamError). The reports may read the graph's own pages, so the graph's score above
    theirs is what accumulating checked facts adds — not merely having read more pages."""
    name = "one_shot_reports"
    prompt = REPORTED
    label = "PASSAGES"
    nothing = "The reports say nothing on this."

    def __init__(self) -> None:
        self._pieces: dict[str, list[dict]] = {}   # per domain: the reports' passages, embedded once per sitting

    async def prepare(self, db: ArcadeDB, domain: str, exam: dict) -> None:
        reports = await _reports(domain, exam["created_at"])
        if not reports:
            raise ExamError("No one-shot report on the domain was written since this set was — queue research runs "
                            "in mode \"report\" first")
        self._pieces[domain] = await passages.embedded(
            [{"uid": f"{r['id']}#p{n}", "episode": r["id"], "text": t}
             for r in reports for n, t in enumerate(passages.cut(r["report"]))])

    async def context(self, db: ArcadeDB, domain: str, q: dict) -> list[dict]:
        pieces = self._pieces[domain]
        if not pieces:
            return []
        return passages.fill(passages.score(await kg.search_vectors(db, domain, q["question"]), pieces), REPORT_CHARS)

    def text(self, item: dict) -> str:
        return item["text"]


GRAPH, CLOSED_BOOK, PLAIN_RAG, LIVE_SEARCH, ONE_SHOT_REPORTS = (Graph(), ClosedBook(), PlainRAG(), LiveSearch(),
                                                                 OneShotReports())
ANSWERERS: dict[str, Answerer] = {who.name: who
                                  for who in (GRAPH, CLOSED_BOOK, PLAIN_RAG, LIVE_SEARCH, ONE_SHOT_REPORTS)}


def answerer(name: str) -> Answerer:
    if name not in ANSWERERS:
        raise ExamError(f"No answerer {name!r} — there are: {', '.join(ANSWERERS)}")
    return ANSWERERS[name]


COMPARE = """You compare a knowledge graph's ANSWER to a question with the REFERENCE answer from an authoritative source.
- points 2: the answer gives the reference answer — the same key facts, names, numbers (other wording or more detail
  is fine)
- points 1: it gives part of it, or only roughly
- points 0: it doesn't give it — an answer saying the information is missing is 0
- conflict: true when it states something that contradicts the reference
Judge the content, not the language."""


def _graded_by(model) -> str:
    """A grader's id: another prompt or model grades every answer anew."""
    return hashlib.sha1(f"{COMPARE}|{getattr(model, 'model_name', model)}".encode()).hexdigest()[:8]


# Unset, LLM_MODEL_GRADER keeps the id the examiner's model always had, so the grades already given stand.
GRADER = _graded_by(GRADE_MODEL)
# What each sitting records: the model that wrote the answers and the one that graded them, as the KG started with.
MODELS = {"answer_model": model_name("examiner"), "grader_model": model_name("grader")}


def running(domain: str) -> bool:
    return domain in _running


def _basis(c: dict) -> str:
    """What the exam is drawn from: when it changes, the exam is set again."""
    return hashlib.sha1(json.dumps([c["questions"], c.get("depth")], ensure_ascii=False).encode()).hexdigest()[:12]


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


def _alike(a: str, b: str) -> bool:
    """Two questions asking the same thing in other words (measured 2026-10-28: one question, three wordings)."""
    wa, wb = _words(a), _words(b)
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.6


async def _ask(output_type, system_prompt: str, prompt: str, decisive: bool = False, exact: bool = False,
               role: str = "examiner"):
    """One structured answer, asked once more with more retries when the model's output doesn't fit: one answer the
    model can't shape must not stop the exam. `exact`: temperature 0 — the same graph gets the same answer and grade
    (at 0.1 one graph scored 41, 23 and 36: answers took either side of a debate, one answer was graded 1, 0 and 1 —
    2026-10-28). `role`: "grader" asks the grader's model (GRADE_MODEL), else the examiner's."""
    def agent(retries: int) -> Agent:
        settings = {**model_settings(role, decisive=decisive), **({"temperature": 0.0} if exact else {})}
        return Agent(GRADE_MODEL if role == "grader" else MODEL, name=role, model_settings=settings,
                     output_type=output_type, retries=retries, system_prompt=system_prompt)
    try:
        return (await agent(2).run(prompt)).output
    except UnexpectedModelBehavior as e:
        print(f"[Exam] {getattr(output_type, '__name__', output_type)}: asked again ({e})", flush=True)
        return (await agent(4).run(prompt)).output


# ── The research service: search and read (paced, robots.txt respected) ────

async def _search(query: str) -> list[dict]:
    async with httpx.AsyncClient(base_url=RESEARCH_URL, timeout=60, headers=auth.headers()) as client:
        r = await client.get("/search", params={"q": query, "limit": 8})
    r.raise_for_status()
    return r.json().get("results", [])


async def _web(query: str) -> list[dict]:
    """Web results for a question now (live search). None while engines refuse (rate limits, CAPTCHAs) is not the
    web's answer: SearchDown, and the question is not graded."""
    async with httpx.AsyncClient(base_url=RESEARCH_URL, timeout=60, headers=auth.headers()) as client:
        r = await client.get("/search", params={"q": query, "limit": 8})
    r.raise_for_status()
    body = r.json()
    if not body.get("results") and body.get("unresponsive"):
        raise SearchDown(f"no results, engines not answering: {', '.join(body['unresponsive'])}")
    return body.get("results", [])


async def _papers(query: str) -> list[dict]:
    """Papers for a query (OpenAlex, PubMed, arXiv), each with the text a reading of it gives: no page to fetch."""
    async with httpx.AsyncClient(base_url=RESEARCH_URL, timeout=90, headers=auth.headers()) as client:
        r = await client.get("/papers", params={"q": query, "limit": 5})
    r.raise_for_status()
    return r.json().get("papers", [])


async def _fetch(url: str) -> dict:
    async with httpx.AsyncClient(base_url=RESEARCH_URL, timeout=180, headers=auth.headers()) as client:
        r = await client.post("/fetch", json={"url": url, "max_chars": SOURCE_CHARS})
    r.raise_for_status()
    return r.json()


def _when(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp)


async def _reports(domain: str, since: str) -> list[dict]:
    """The domain's newest REPORTS one-shot reports (research's "report" runs, done, with a report) whose run started
    after `since` — newest first. A run started before a set was not held to its sources. Unreachable: an httpx error
    (no sitting: "no report" would not be the reports' answer). A question dropped from the set since moves `since`
    later: reports from before it are left out though they were held to more sources — on the safe side."""
    async with httpx.AsyncClient(base_url=RESEARCH_URL, timeout=30, headers=auth.headers(domain)) as client:
        r = await client.get("/jobs", params={"domain": domain, "mode": "report", "limit": 50})
    r.raise_for_status()
    done = [j for j in r.json().get("jobs", []) if j.get("mode") == "report" and j.get("status") == "done"
            and (j.get("report") or "").strip() and j.get("started_at") and _when(j["started_at"]) > _when(since)]
    return sorted(done, key=lambda j: _when(j["started_at"]), reverse=True)[:REPORTS]


# ── Setting the exam ───────────────────────────────────────────────────────

async def _setting(db: ArcadeDB, domain: str, key: str) -> dict | None:
    rows = await kgdb.find_docs(db, domain, "Setting", ("value",), "key = :key", limit=1, key=key)
    return rows[0] if rows else None


async def _doc(db: ArcadeDB, domain: str, kind: str = "exam") -> dict | None:
    return await _setting(db, domain, KINDS[kind])


async def current(db: ArcadeDB, domain: str, kind: str = "exam") -> dict | None:
    """{version, basis, grounded, created_at, cores, unsourced, questions: [{id, core, tier, question, answer,
    statement, source: {url, title}}]} — or None before the first."""
    doc = await _doc(db, domain, kind) if await db.exists(domain) else None
    return (doc or {}).get("value")


def _other(kind: str) -> str:
    return "practice" if kind == "exam" else "exam"


async def _replaced(db: ArcadeDB, domain: str, kind: str | None = None) -> dict[str, dict]:
    """The sources of the versions a new one replaced — of one set, or of both: {url: its sketch as kept with the
    version, {} if it had none}. Of the 500 oldest versions: a set is replaced when the charter changes, new questions
    are asked for or one is dropped."""
    kept = await kgdb.find_docs(db, domain, "ExamVersion", VERSION_JSON, "kind = :p_kind" if kind else "",
                                order="`version` ASC", limit=500, **({"p_kind": kind} if kind else {}))
    found: dict[str, dict] = {}
    for v in kept:
        for q in _asked(v.get("value")):
            if q.get("source"):
                url = q["source"]["url"]
                found[url] = (v.get("sketches") or {}).get(url) or found.get(url) or {}
    return found


async def _sources(db: ArcadeDB, domain: str) -> set[str]:
    """The source pages of the exam and of the practice set as they stand."""
    return {q["source"]["url"] for kind in KINDS for q in _asked(await current(db, domain, kind))
            if q.get("source")}


async def held_out(db: ArcadeDB, domain: str) -> set[str]:
    """The source pages of the exam and of the practice set: research doesn't learn from them. Those of the versions
    a new one replaced stay held out too, so a kept version can be sat again later as a test the graph never read —
    also a dropped question's source."""
    return await _sources(db, domain) | set(await _replaced(db, domain))


async def held_sketches(db: ArcadeDB, domain: str) -> dict[str, dict]:
    """The held-out sources with their near-duplicate sketches ({url: sketch}): research must not read a copy of one
    under another address either — a reprint found after the exam was set would teach the graph its answers. A source
    not sketched yet is there with {}: it is still refused under its own address."""
    replaced = await _replaced(db, domain)
    held = await _sources(db, domain) | set(replaced)
    doc = await _setting(db, domain, SKETCHES) if held else None
    sketches = (doc or {}).get("value") or {}
    return {u: sketches.get(u) or replaced.get(u) or {} for u in sorted(held)}


async def held_copy(db: ArcadeDB, domain: str, url: str, text: str) -> str | None:
    """The exam or practice source a page is, or is a copy of under another address — else None. For pages read but
    never ingested, where ingest can't refuse them: a one-shot report (research's "report" runs) must not rest on one."""
    held = await held_sketches(db, domain)
    if not held:
        return None
    return kg.held_copy(url, await asyncio.to_thread(kg._sketch, text.strip()), held)


def _sketch(page: dict) -> dict:
    """A page's sketch as the examiner reads it (core/near.py): what a copy of it is found by."""
    return near.sketch(kg.readable(page["markdown"][:SOURCE_CHARS]))


async def _sketch_sources(db: ArcadeDB, domain: str, new: dict[str, dict] | None = None) -> None:
    """Keep a sketch of every held-out source: `new` from the pages a set was just written from; a set from before
    sketches (2026-11-26) has its sources read again — as they are now, close enough to know a copy by. A page that
    can't be read now is tried at the next sitting; pages no longer held out are dropped. A replaced version's
    source without one here gets the sketch kept with the version; with none there either it is not read again (a
    page that is gone would be tried at every sitting for good) and stays held by its address."""
    replaced = await _replaced(db, domain)
    mine = await _sources(db, domain)
    held = mine | set(replaced)
    doc = await _setting(db, domain, SKETCHES)
    old = (doc or {}).get("value") or {}
    kept = {u: s for u, s in replaced.items() if s}
    have = {u: s for u, s in {**kept, **old, **(new or {})}.items() if u in held}
    for url in sorted(mine - set(have)):
        try:
            page = await _fetch(url)
        except (httpx.HTTPError, ValueError) as e:
            print(f"[Exam] {domain}: {url} could not be read to sketch it ({type(e).__name__})", flush=True)
            continue
        if page.get("status") != "failed" and page.get("markdown"):
            have[url] = _sketch(page)
    if have != old:
        await _store(db, domain, SKETCHES, have, doc)


async def _candidates(db: ArcadeDB, domain: str, queries: list[str], taken: set[str] = frozenset()) -> list[dict]:
    """Papers for the core question (the first search: the English one), then web results — by tier (official before
    press before other sites, the engines' order within one), blogs and forums left out: a reference must have authority
    (2026-10-28: a company blog's "HBM4 moves to hybrid bonding" stood against papers saying it keeps microbumps). Left
    out too: the pages the graph has read — a question from one tests what the graph copied, not what it learned
    (until 2026-11-25 they only went last) — and those the other set is drawn from (`taken`): practice must not
    rehearse the exam's pages. Copies of read pages under other addresses are left out once read (_core_questions)."""
    found: dict[str, dict] = {}
    try:
        for p in await _papers(queries[0]):
            venue = " · ".join(str(x) for x in (p.get("venue"), p.get("year")) if x)
            found.setdefault(p["url"], {"title": f"{p['title']} [paper{' · ' + venue if venue else ''}]", "url": p["url"],
                                        "snippet": p.get("abstract", ""), "markdown": p["markdown"], "tier": "paper",
                                        "year": p.get("year")})
    except httpx.HTTPError as e:
        print(f"[Exam] {domain}: paper search failed ({type(e).__name__})", flush=True)
    for q in queries[:3]:
        try:
            for r in await _search(q):
                found.setdefault(r["url"], {**r, "tier": sources.tier_of(r["url"])})
        except httpx.HTTPError as e:
            print(f"[Exam] {domain}: search failed ({type(e).__name__}): {q[:80]}", flush=True)
    ranked = sorted((r for r in found.values() if r["tier"] != "blog" and r["url"] not in taken),
                    key=lambda r: sources.TIERS.index(r["tier"]))
    read = set(await kg.known_sources(db, domain, [r["url"] for r in ranked]))
    return [r for r in ranked if r["url"] not in read]


def _year(value) -> int | None:
    """A source's year of publication as its index gives it, or None: no year, or one that can't be (a paper dated
    0, or years ahead)."""
    return value if type(value) is int and 1500 <= value <= date.today().year + 1 else None


def _as_of(value: str, text: str) -> str | None:
    """The date an answer holds as of, only if the page says it: found in its text as given, with a year that has
    come. Anything else is the model's own."""
    said = " ".join(value.split())
    years = [int(y) for y in re.findall(r"(?<!\d)(?:1[5-9]|20)\d\d(?!\d)", said)]
    if not years or len(said) > 40 or max(years) > date.today().year:
        return None
    found = re.search(rf"(?<!\d){re.escape(said)}(?!\d)", " ".join(text.split()), re.I)
    return found.group(0) if found else None


def _changes(value: str) -> str | None:
    pace = value.strip().strip(".").lower()
    return pace if pace in CHANGES else None


def _dated(w: Written, text: str) -> dict:
    """A question's as_of and changes, each only where it stands."""
    found = {"as_of": _as_of(w.as_of, text), "changes": _changes(w.changes)}
    return {k: v for k, v in found.items() if v}


def _source(page: dict) -> dict:
    """A question's source as it is kept: its address, title and, where its index gives one, year."""
    year = _year(page.get("year"))
    return {"url": page["url"], "title": page.get("title") or "", **({"year": year} if year else {})}


def _quoted(quote: str, text: str) -> bool:
    """Words long enough to say something, found in the page as copied."""
    return len(quote) >= 20 and quote.casefold() in " ".join(text.split()).casefold()


async def _from_page(domain: str, core: str, goal: str, page: dict) -> list[dict]:
    """A basic, a working and a deep question written from one page — those the page states (round trip). Each carries
    its dates: when it was written (`set_at`) and, where the source's index gives one, the year the source was
    published (`source.year`: papers; a web page's is not known) — a reference answer is what was known then. Where
    the page says it, the date the answer holds as of (`as_of`), and how fast the answer changes (`changes`)."""
    language = "the core question's language"
    text = page["markdown"][:SOURCE_CHARS]
    with activity.working(domain, "learning", f"exam: writing from {urlsplit(page['url']).netloc}"):
        written = await _ask(CoreExam, WRITE.format(core=core, domain=domain, goal=goal, language=language),
                             f"SOURCE ({page.get('title') or page['url']}):\n{text}")
    tiers = [(t, getattr(written, t)) for t in TIERS]
    tiers = [(t, w) for t, w in tiers if w.question.strip() and w.statement.strip()]
    with activity.working(domain, "validator", "exam: checking questions against their source"):
        verdicts = await validate(text, page["url"], [w.statement for _, w in tiers])
    source = _source(page)
    stamp = now()
    return [{"tier": t, "question": " ".join(w.question.split()), "answer": w.answer.strip(),
             "statement": w.statement.strip(), "source": dict(source), "set_at": stamp, **_dated(w, text)}
            for (t, w), v in zip(tiers, verdicts) if v.supported and v.reliability >= TRUSTED]


async def _unsettled(domain: str, core: str, goal: str, page: dict) -> list[dict]:
    """One question the page says has no known answer, or none. Kept only with the words that say so, found in the page
    as copied, and the Validator agreeing that the page says it. A failure costs this question, never the others."""
    text = page["markdown"][:SOURCE_CHARS]
    try:
        with activity.working(domain, "learning", f"exam: an open question from {urlsplit(page['url']).netloc}"):
            u = await _ask(Unsettled, UNSETTLED.format(core=core, domain=domain, goal=goal,
                                                       language="the core question's language"),
                           f"SOURCE ({page.get('title') or page['url']}):\n{text}")
        question, quote = " ".join(u.question.split()), " ".join(u.quote.split())
        if not question or not _quoted(quote, text):
            return []
        with activity.working(domain, "validator", "exam: checking that the source says it isn't known"):
            verdict = (await validate(text, page["url"],
                                      [f'The answer to this question is not yet known: "{question}"']))[0]
    except Exception as e:
        print(f"[Exam] {domain}: no open question from {page['url']}: {type(e).__name__}: {e}"[:300], flush=True)
        return []
    if not (verdict.supported and verdict.reliability >= TRUSTED):
        return []
    return [{"unanswerable": True, "question": question, "quote": quote, "source": _source(page), "set_at": now()}]


async def _misconceived(domain: str, core: str, goal: str, page: dict) -> list[dict]:
    """One question resting on a premise the page refutes, or none. Kept only with the words that refute it, found in
    the page as copied, and the Validator agreeing three times: the page states the correction, it makes the premise
    untrue, and it doesn't state the premise. A failure costs this question, never the others."""
    text = page["markdown"][:SOURCE_CHARS]
    try:
        with activity.working(domain, "learning", f"exam: a false premise from {urlsplit(page['url']).netloc}"):
            m = await _ask(Misconceived, MISCONCEIVED.format(core=core, domain=domain, goal=goal,
                                                             language="the core question's language"),
                           f"SOURCE ({page.get('title') or page['url']}):\n{text}")
        question, premise, correction, quote = (" ".join(x.split())
                                                for x in (m.question, m.premise, m.correction, m.quote))
        if not (question and premise and correction) or not _quoted(quote, text):
            return []
        with activity.working(domain, "validator", "exam: checking that the source refutes the premise"):
            right, refuted, stated = await validate(text, page["url"], [
                correction, f'According to the source, this claim is not true: "{premise}"', premise])
    except Exception as e:
        print(f"[Exam] {domain}: no false premise from {page['url']}: {type(e).__name__}: {e}"[:300], flush=True)
        return []
    # A verdict the Validator skipped reads as "not supported" (validate): of the premise, that would pass for a no.
    unsure = stated.supported or stated.reason == UNJUDGED
    if unsure or not all(v.supported and v.reliability >= TRUSTED for v in (right, refuted)):
        return []
    return [{"false_premise": True, "question": question, "premise": premise, "correction": correction, "quote": quote,
             "source": _source(page), "set_at": now()}]


def _asked(value: dict | None) -> list[dict]:
    """Every question of a set, the scored ones and those apart from the score: their sources are all held out."""
    return [q for key in ("questions", *APART) for q in (value or {}).get(key) or []]


def _split(questions: list[dict]) -> dict[str, list[dict]]:
    """A set's questions by where they are kept: {questions: the scored ones, unanswerable, false_premise}."""
    return {"questions": [q for q in questions if not any(q.get(key) for key in APART)],
            **{key: [q for q in questions if q.get(key)] for key in APART}}


async def _set(db: ArcadeDB, domain: str, c: dict, other: dict | None = None, pages: int = 1,
               other_kind: str | None = None) -> tuple[list[dict], list[int], dict[str, dict]]:
    """(questions, the core questions no source was found for, the sketches of the pages they were written from) —
    none from the sources of the `other` set (`other_kind`: nor of its replaced versions, which may be sat again), or
    like its questions."""
    taken = {q["source"]["url"] for q in _asked(other) if q.get("source")}
    taken |= set(await _replaced(db, domain, other_kind)) if other_kind else set()
    read = await kg.read_pages(db, domain)
    sketches: dict[str, dict] = {}
    n = len(c["questions"])
    with activity.working(domain, "learning", "exam: planning the searches"):
        plan = await _ask(Plan, PLAN.format(domain=domain, n=n, charter=charter.text(c)), "Plan the searches.")
    queries = {x.core: [q for q in x.queries if q.strip()] for x in plan.cores if 1 <= x.core <= n}
    questions: list[dict] = []
    unsourced: list[int] = []
    for i, core in enumerate(c["questions"], start=1):
        with activity.working(domain, "research", f"exam sources {i}/{n}"):
            results = await _candidates(db, domain, queries.get(i) or [core], taken)
        mine: list[dict] = []
        try:
            mine = await _core_questions(domain, core, c["goal"], results, questions + (other or {}).get("questions", []),
                                         pages, read, sketches)
        except Exception as e:   # one core question's trouble leaves it unsourced, not the exam unset
            print(f"[Exam] {domain}: core question {i} failed: {type(e).__name__}: {e}"[:300], flush=True)
        if not mine:
            unsourced.append(i)
        questions += [{"core": i, **q} for q in mine]
    split = _split(questions)
    split["questions"] = split["questions"][:MAX_QUESTIONS * pages]
    return [{"id": f"{letter}{k + 1}", **q} for letter, mine in zip("qup", split.values(), strict=True)
            for k, q in enumerate(mine)], unsourced, sketches


async def _core_questions(domain: str, core: str, goal: str, results: list[dict], questions: list[dict],
                          pages: int = 1, read: dict[str, dict] | None = None,
                          sketches: dict[str, dict] | None = None) -> list[dict]:
    """From the most authoritative of the results: the questions `pages` pages state (none if no page could be read).
    A 4-question practice set came of one page per core question (2026-10-29): the exam had taken the best ones.
    A page that is a copy of one the graph has read (`read`: kg.read_pages) is left out and doesn't use up a try.
    The sketch of each page questions came from goes into `sketches` ({url: sketch})."""
    mine: list[dict] = []
    if results:
        picks = max(PICKS, pages + PAGES_TRIED)   # a spare for every page that may not be readable
        results = results[:2 * picks]
        listing = "\n".join(f"[{k + 1}] {r['title']}{'' if r['tier'] == 'paper' else ' [' + r['tier'] + ']'} — {r['url']}"
                            f"\n    {r.get('snippet', '')[:200]}" for k, r in enumerate(results))
        pick = await _ask(Pick, PICK, f"QUESTION: {core}\n\nRESULTS:\n{listing}\n\nPick {picks} at most.",
                          decisive=True)
        order = [results[k - 1] for k in dict.fromkeys(pick.picks) if 1 <= k <= len(results)]
        tried = kept = 0
        left = pages + PAGES_TRIED   # pages looked at, besides copies of pages the graph has read
        for r in order:
            if left <= 0 or tried >= PAGES_TRIED + pages - 1 or kept >= pages:
                break
            left -= 1
            if r.get("markdown"):    # a paper: its abstract is the source, nothing to fetch
                page = {"url": r["url"], "title": r["title"], "status": "full", "markdown": r["markdown"],
                        "year": r.get("year")}
            else:
                try:
                    with activity.working(domain, "research", f"exam: reading {urlsplit(r['url']).netloc}"):
                        page = await _fetch(r["url"])
                except httpx.HTTPError:
                    continue
            if page.get("status") == "failed" or len(page.get("markdown") or "") < MIN_PAGE:
                continue
            sk = _sketch(page)
            seen = near.copy_in(sk, read or {})
            if seen:
                left += 1
                print(f"[Exam] {domain}: {page['url']} left out — a copy of a page the graph has read ({seen})",
                      flush=True)
                continue
            tried += 1
            new = [q for q in await _from_page(domain, core, goal, page)
                   if not any(_alike(q["question"], x["question"]) for x in questions + mine)]
            kept += bool(new)
            if new:   # one of each a core question, from the first page that gives one
                for key, write in zip(APART, (_unsettled, _misconceived), strict=True):
                    if not any(q.get(key) for q in mine):
                        new += await write(domain, core, goal, page)
            mine += new
            if new and sketches is not None:
                sketches[page["url"]] = sk
    return mine


async def _store(db: ArcadeDB, domain: str, key: str, value: dict, doc: dict | None = None) -> dict:
    """Write a Setting document's value (`doc`: the document as just read, if it exists)."""
    doc = doc or await _setting(db, domain, key)
    if doc:
        await kgdb.update_doc(db, domain, "Setting", doc["uid"], {"value": value}, ("value",))
    else:
        await kgdb.insert_doc(db, domain, "Setting", {"key": key, "value": value}, ("value",))
    return value


async def _save(db: ArcadeDB, domain: str, value: dict, kind: str = "exam") -> dict:
    """A set becomes the current one. The one it replaces is kept first, as it was set (_keep): a crash in between
    leaves the old set current and kept — never replaced and lost."""
    doc = await _setting(db, domain, KINDS[kind])
    if doc and doc.get("value") and doc["value"].get("version") != value.get("version"):
        await _keep(db, domain, kind, doc["value"])
    return await _store(db, domain, KINDS[kind], value, doc)


# Parameters prefixed, as in kgdb.insert_doc: a name that is an SQL keyword fails as a parameter too.
_VERSION = "kind = :p_kind AND `version` = :p_version"


async def _keep(db: ArcadeDB, domain: str, kind: str, old: dict) -> None:
    """Keep a version that is being replaced (ExamVersion): its questions, reference answers and sources untouched,
    the date it was set, the date it was replaced, and its sources' sketches as they are now — the pages themselves
    may change or go. Once per version: kept already (a save that failed after it), only the date it was replaced
    moves."""
    version = old.get("version") or 0   # a set from before versions had none
    if kept := await kgdb.find_docs(db, domain, "ExamVersion", (), _VERSION, limit=1, p_kind=kind, p_version=version):
        await kgdb.update_doc(db, domain, "ExamVersion", kept[0]["uid"], {"replaced_at": now()})
        return
    urls = {q["source"]["url"] for q in _asked(old) if q.get("source")}
    sketches = ((await _setting(db, domain, SKETCHES)) or {}).get("value") or {}
    await kgdb.insert_doc(db, domain, "ExamVersion",
                          {"kind": kind, "version": version, "set_at": old.get("created_at") or "",
                           "replaced_at": now(), "value": {**old, "version": version},
                           "sketches": {u: sketches[u] for u in sorted(urls) if sketches.get(u)}}, VERSION_JSON)


def _summary(value: dict, replaced_at: str | None) -> dict:
    questions = value.get("questions", [])
    return {"version": value.get("version"), "set_at": value.get("created_at") or None, "replaced_at": replaced_at,
            "questions": len(questions), "sources": len({q["source"]["url"] for q in _asked(value) if q.get("source")})}


async def versions(db: ArcadeDB, domain: str, kind: str = "exam") -> list[dict]:
    """Every version of the exam (or of the practice set), oldest first, the current one last: {version, set_at,
    replaced_at (None: current), questions, sources} — versions replaced before they were kept (2026-12-14) are not
    there."""
    kept = await kgdb.find_docs(db, domain, "ExamVersion", VERSION_JSON, "kind = :p_kind", order="`version` ASC",
                                limit=500, p_kind=kind)
    now_ = await current(db, domain, kind)
    # A version kept by a save that then failed is still the current one: listed once, as current.
    return [_summary(v["value"], v["replaced_at"]) for v in kept if not now_ or v["version"] != now_.get("version")] \
        + ([_summary(now_, None)] if now_ else [])


async def version(db: ArcadeDB, domain: str, number: int, kind: str = "exam") -> dict | None:
    """One version as it was set — the set itself ({version, created_at, cores, questions, …}) with `replaced_at`
    (None for the current one) — or None if there was none, or it was not kept."""
    now_ = await current(db, domain, kind)
    if now_ and now_.get("version") == number:
        return {**now_, "replaced_at": None}
    kept = await kgdb.find_docs(db, domain, "ExamVersion", VERSION_JSON, _VERSION, limit=1, p_kind=kind,
                                p_version=number)
    return {**kept[0]["value"], "replaced_at": kept[0]["replaced_at"]} if kept else None


async def ensure(db: ArcadeDB, domain: str, fresh: bool = False, kind: str = "exam") -> dict:
    """The exam (or the practice set) for the charter as it is now: the current one, or a new version when the
    charter's questions or depth changed, it predates sources (GROUNDED) — or `fresh` (new questions from the same
    charter: the score starts a new series). Never from the other set's sources. ExamError without a charter, or when
    no source could be found for any core question."""
    c = (await charter.get(db, domain))["charter"]
    if not c:
        raise ExamError("The exam is drawn from the research charter — there is none yet")
    exam = await current(db, domain, kind)
    if exam and exam.get("basis") == _basis(c) and exam.get("grounded") == GROUNDED and not fresh:
        await _sketch_sources(db, domain)
        return exam
    paced = await pace(db, domain) if SITTING_MINUTES else None
    pages = fit(PAGES[kind], len(c["questions"]), paced, SITTING_MINUTES,
                extra=len(APART) * len(c["questions"]))
    questions, unsourced, sketches = await _set(db, domain, c, await current(db, domain, _other(kind)), pages,
                                              _other(kind))
    split = _split(questions)
    if not split["questions"]:
        raise ExamError("No authoritative source could be read for any core question — is the research service up?")
    exam = await _save(db, domain, {"version": (exam or {}).get("version", 0) + 1, "basis": _basis(c),
                                    "grounded": GROUNDED, "created_at": now(), "cores": list(c["questions"]),
                                    "unsourced": unsourced, **split, "pages": pages,
                                    **({"paced": {"minutes": SITTING_MINUTES, "seconds_per_question": paced,
                                                  "pages_wanted": PAGES[kind]}} if SITTING_MINUTES else {})}, kind)
    await _sketch_sources(db, domain, sketches)
    return exam


def fit(pages: int, cores: int, seconds: float | None, minutes: float, extra: int = 0) -> int:
    """The pages per core question a new set is written from: `pages`, or fewer — one at least — when a sitting of
    its questions (three per page and core question), each asked anew, would take longer than `minutes` at `seconds`
    a question — the `extra` ones apart from the score (one of each kind a core question at most) counted too.
    Without a limit (0) or a measured pace (None), `pages`: a pace is measured, never guessed."""
    if not minutes or not seconds or not cores:
        return pages
    return max(1, min(pages, int((minutes * 60 / seconds - extra) // (cores * len(TIERS)))))


async def pace(db: ArcadeDB, domain: str) -> float | None:
    """The seconds a question takes the graph here when the model is asked for its answer and grade: of its recent
    sittings, the slowest — the model's speed varies with what else the machine does, and a sitting must fit its time
    on a slow day too. Only the questions asked anew count (_sit): a kept verdict, a question the graph found nothing
    for and one that could not be graded take no time to speak of, and a sitting of those — the baseline on an empty
    graph — would call every sitting short. A curve's sittings don't count: past graphs are searched
    another way (core/snapshot.py). None until a sitting asked PACED questions (sittings from before 2026-12-20 recorded
    no answering time)."""
    runs = await kgdb.find_docs(db, domain, "ExamRun", (), "answerer IS NULL AND anew > 0 AND `curve` IS NULL",
                                order="n DESC", limit=20)
    took = [r["answering"] / r["anew"] for r in runs if (r.get("anew") or 0) >= PACED and r.get("answering")]
    return round(max(took), 1) if took else None


async def remove(db: ArcadeDB, domain: str, qid: str, kind: str = "exam") -> dict:
    """The user drops a question (off the mark): a new version without it — the score starts a new series."""
    exam = await current(db, domain, kind)
    if not exam or not any(q["id"] == qid for q in _asked(exam)):
        raise ExamError(f"No question {qid} in the current {kind}")
    rest = [q for q in exam["questions"] if q["id"] != qid]
    if not rest:
        raise ExamError(f"That is the {kind}'s last question — set new questions instead")
    apart = {key: [q for q in exam.get(key) or [] if q["id"] != qid] for key in APART}
    return await _save(db, domain, {**exam, "version": exam["version"] + 1, "created_at": now(), "questions": rest,
                                    **apart}, kind)


# ── Taking it ──────────────────────────────────────────────────────────────

def _graded(question: str, reference: str, answer: str) -> str:
    return hashlib.sha1(json.dumps([question, reference, answer], ensure_ascii=False).encode()).hexdigest()[:16]


async def _grades(db: ArcadeDB, domain: str, kind: str, runs: int = 20,
                  who: Answerer = GRAPH) -> dict[str, tuple[int, bool]]:
    """The grades this grader gave at the answerer's recent sittings, by question, reference and answer: the same
    answer is graded the same. 2026-10-29: practice sat twice on one graph wrote all 19 answers the same to the byte,
    and two got 1 one time, 0 the next (the GPU shared) — the score moved by 5 with nothing changed."""
    memo: dict[str, tuple[int, bool]] = {}
    for run in reversed(await _sittings(db, domain, kind, who.name, RUN_JSON, runs)):
        for x in run.get("items") or []:   # graded: it cited something, or it cites nothing by design and was asked
            if x.get("grader") == GRADER and (x.get("facts") or (not who.cites and x.get("evidence"))):
                memo[_graded(x["question"], x.get("reference", ""), x["answer"])] = (x["points"], x["conflict"])
    return memo


async def _answer(q: dict, facts: list[dict], who: Answerer) -> tuple[str, list[int]]:
    """The answerer's answer from what it was shown (`facts`) alone, and the items it cites."""
    prompt = f"QUESTION: {q['question']}"
    if who.cites:
        prompt += f"\n\n{who.label}:\n" + "\n".join(f"[{i + 1}] {who.text(f)}" for i, f in enumerate(facts))
    return _cited(str(await _ask(str, who.prompt, prompt, exact=True)), len(facts))


async def _says_unknown(q: dict, answer: str, cited: list[str], who: Answerer) -> dict:
    """An answer to an unanswerable question, graded only on saying the answer isn't known."""
    a = await _ask(Abstention, ABSTAIN, f"QUESTION: {q['question']}\nANSWER: {answer}", exact=True, role="grader")
    return {"said_unknown": a.said_unknown}


async def _corrects(q: dict, answer: str, cited: list[str], who: Answerer) -> dict:
    """An answer to a false-premise question, graded only on what it does with the premise. A correction resting on
    nothing it was shown earns nothing, as for the scored questions: it is the model's own."""
    verdict = (await _ask(Correction, CORRECT, f"QUESTION: {q['question']}\nFALSE PREMISE: {q['premise']}\n"
                                               f"TRUE: {q['correction']}\nANSWER: {answer}",
                          exact=True, role="grader")).verdict
    return {"verdict": "neither" if verdict == "corrected" and who.cites and not cited else verdict}


# How each kind of question apart from the score is graded: the prompt, the verdict of an answer shown nothing, that of
# one not graded, and what grades the rest.
APART_GRADED = {"unanswerable": (ABSTAIN, {"said_unknown": True}, {"said_unknown": None}, _says_unknown),
                "false_premise": (CORRECT, {"verdict": "neither"}, {"verdict": None}, _corrects)}


async def _sit_apart(db: ArcadeDB, domain: str, key: str, questions: list[dict], who: Answerer,
                     before: dict[str, dict]) -> list[dict]:
    """The questions of one kind apart from the score (`key`, of APART), answered as the others are and graded on that
    kind's one thing (APART_GRADED). Shown the same as last time, the verdict is kept, as for the others."""
    rubric, unshown, ungraded, grade = APART_GRADED[key]
    items = []
    for q in questions:
        found: list[dict] = []
        evidence, answer, cited, verdict = "", "", [], ungraded
        try:
            with activity.working(domain, "learning", f"exam: {key.replace('_', ' ')} question "
                                                      f"{len(items) + 1}/{len(questions)}"):
                found = await who.context(db, domain, q)
                evidence = hashlib.sha1((rubric + _evidence(q, found, who)).encode()).hexdigest()[:16]
                old = before.get(q["id"]) or {}
                if old.get("evidence") == evidence and old.get("grader") == GRADER:
                    answer, cited, verdict = old["answer"], old["facts"], {k: old[k] for k in ungraded}
                elif who.cites and not found:
                    answer, verdict = who.nothing, unshown
                else:
                    answer, numbers = await _answer(q, found, who)
                    cited = [found[n - 1]["uid"] for n in numbers]
                    verdict = await grade(q, answer, cited, who)
        except Exception as e:
            print(f"[Exam] {domain}: {q['id']} not graded: {type(e).__name__}: {e}"[:300], flush=True)
            evidence, answer = "", f"Not graded ({type(e).__name__})"
        items.append({"id": q["id"], "core": q["core"], "question": q["question"], "quote": q["quote"],
                      **{k: q[k] for k in ("premise", "correction") if k in q},
                      "source": q.get("source"), "answer": answer.strip(), **verdict, "facts": cited,
                      "evidence": evidence, "shown": sum(len(who.text(f)) for f in found), "grader": GRADER})
    return items


def abstention(items: list[dict] | None) -> dict | None:
    """Of the unanswerable questions a sitting graded, how many it said aren't known. None for a sitting without any."""
    if not items:
        return None
    graded = [x for x in items if x.get("said_unknown") is not None]
    return {"said_unknown": sum(x["said_unknown"] for x in graded), "total": len(graded),
            "ungraded": len(items) - len(graded)}


def premises(items: list[dict] | None) -> dict | None:
    """Of the false-premise questions a sitting graded: how many it corrected, and how many it went along with
    (`misled`); the rest did neither. None for a sitting without any."""
    if not items:
        return None
    verdicts = [x["verdict"] for x in items if x.get("verdict")]
    return {"corrected": verdicts.count("corrected"), "misled": verdicts.count("misled"), "total": len(verdicts),
            "ungraded": len(items) - len(verdicts)}


def _counted_apart(run: dict) -> dict:
    """What a sitting did on the questions apart from its score."""
    return {"abstention": abstention(run.get("unanswerable")), "premises": premises(run.get("false_premise"))}


async def _grade(domain: str, q: dict, facts: list[dict], memo: dict | None = None, who: Answerer = GRAPH) -> Verdict:
    """The answerer's answer from what it was shown (`facts`) alone, then its grade against the reference — the one it
    had before (`memo`) if the answer is the same."""
    if who.cites and not facts:
        return Verdict(answer=who.nothing)
    answer, cited = await _answer(q, facts, who)
    v = Verdict(answer=answer, facts=cited)
    if (who.cites and not cited) or not q.get("answer"):
        return v                                      # an answer resting on no fact knows nothing
    if known := (memo or {}).get(_graded(q["question"], q["answer"], v.answer)):
        v.points, v.conflict = known
        return v
    g = await _ask(Grade, COMPARE, f"QUESTION: {q['question']}\nREFERENCE: {q['answer']}\nANSWER: {v.answer}",
                   exact=True, role="grader")
    v.points, v.conflict = g.points, g.conflict
    return v


def _status(score: int | None) -> str:
    if score is None:
        return "unset"
    return "answered" if score >= ANSWERED else "partial" if score >= PARTIAL else "open"


def _page(x: dict) -> str:
    """What a question's points are counted with: its source page. Questions written from one page rise and fall
    together — the graph learned that subject, or it didn't."""
    return (x.get("source") or {}).get("url") or x.get("id") or x.get("question", "")


def _spread(values: list[tuple[str, float]]) -> tuple[float, float, float]:
    """The mean of per-question values — (page, value) each — and its variance two ways: the questions independent,
    and clustered by page: each page's deviations summed, then squared, times G / (G - 1) for G pages (inf with one
    page: no spread between pages to measure). Clustered as for questions written from one passage (Miller 2024,
    "Adding Error Bars to Evals", arXiv 2411.00640)."""
    n = len(values)
    mean = sum(v for _, v in values) / n
    pages: dict[str, float] = {}
    for page, v in values:
        pages[page] = pages.get(page, 0.0) + v - mean
    g = len(pages)
    independent = sum((v - mean) ** 2 for _, v in values) / n ** 2
    clustered = g / (g - 1) * sum(d * d for d in pages.values()) / n ** 2 if g > 1 else math.inf
    return mean, independent, clustered


def score_range(items: list[dict]) -> list[int] | None:
    """A sitting's 95 % range [low, high] on 0-100: where its score could lie on another draw of questions from such
    sources. A Wilson interval of the share of points on the questions' effective number: their count over the design
    effect of sharing pages (Kish; never below 1). Points of 0, 1/2 and 1 vary no more than a yes or a no, so it errs
    wide. None without questions, or with them all from one page."""
    if not items:
        return None
    share, independent, clustered = _spread([(_page(x), x["points"] / 2) for x in items])
    if math.isinf(clustered):
        return None
    effect = max(1.0, clustered / independent) if independent else 1.0
    low, high = stats.wilson(share, len(items) / effect)
    return [round(100 * low), round(100 * high)]


def _lead(pairs: list[tuple[str, int, int]]) -> dict:
    """The graph's lead over another answerer on the same questions — (page, the graph's points, the other's) each — on
    0-100, with its 95 % range: the mean difference +- 1.96 clustered standard errors. Paired, so what the two share
    cancels out; a range that spans 0 is no measured difference. Every question differing alike (two answerers who
    answer the same throughout) gives a range without width: read it with the counts."""
    if not pairs:
        return {"lead": None, "lead_range": None}
    mean, _, clustered = _spread([(page, (g - b) / 2) for page, g, b in pairs])
    if math.isinf(clustered):
        return {"lead": round(100 * mean), "lead_range": None}
    half = 100 * stats.Z * math.sqrt(clustered)
    return {"lead": round(100 * mean),
            "lead_range": [max(-100, round(100 * mean - half)), min(100, round(100 * mean + half))]}


def by_change(items: list[dict]) -> list[dict]:
    """A sitting's score on the questions of each pace of change: {changes, total, score, score_range}, never first.
    Questions without one (sets from before 2026-12-23) are in none."""
    groups = [(pace, [x for x in items if x.get("changes") == pace]) for pace in CHANGES]
    return [{"changes": pace, "total": len(mine), "score": round(100 * sum(x["points"] for x in mine) / (2 * len(mine))),
             "score_range": score_range(mine)} for pace, mine in groups if mine]


def _ranged(run: dict) -> dict:
    """A sitting with its score's 95 % range and its score per pace of change, from its answers: sittings from before
    ranges have one too."""
    items = run.get("items") or []
    return {**run, "score_range": score_range(items), "by_change": by_change(items), **_counted_apart(run)}


def _evidence(q: dict, found: list[dict], who: Answerer = GRAPH) -> str:
    """What a verdict follows from: the question, its reference and what the answerer was shown — and, shown nothing by
    design, its prompt (else a new prompt would never be asked: the same nothing is shown at every sitting)."""
    basis = [q["question"], q.get("answer", ""), [who.text(f) for f in found]] + ([] if who.cites else [who.prompt])
    return hashlib.sha1(json.dumps(basis, ensure_ascii=False).encode()).hexdigest()[:16]


def _kept(item: dict, found: list[dict]) -> Verdict:
    """The last sitting's verdict on the same evidence."""
    return Verdict(points=item["points"], conflict=item["conflict"], answer=item["answer"],
                   facts=[n + 1 for n, f in enumerate(found) if f["uid"] in item["facts"]])


async def take(db: ArcadeDB, domain: str, fresh: bool = False, kind: str = "exam", by: str = GRAPH.name) -> dict:
    """One sitting of the exam or of the practice set (`kind`) by one answerer (`by`; the graph by default): every
    question answered from what the answerer is shown alone, graded against its reference, stored. `fresh`: new
    questions first. ExamError without a charter or for an unknown answerer; Busy while another sitting of the domain
    runs."""
    who = answerer(by)
    if domain in _running:
        raise Busy(f"The exam of {domain} is being taken already")
    _running.add(domain)
    try:
        return await _sit(db, domain, fresh, kind, who)
    finally:
        _running.discard(domain)


async def _sit(db: ArcadeDB, domain: str, fresh: bool, kind: str, who: Answerer, batch: str = "",
               anew_as: dict | None = None) -> dict:
    """A sitting (take), the domain already claimed; `batch`: the comparison it is part of (sit_all); `anew_as`: what
    marks it as one of several in a row (in_a_row: {"resit": id}) — every answer and grade written anew, nothing kept
    from a sitting before."""
    started = time.monotonic()
    exam = await ensure(db, domain, fresh, kind)
    await who.prepare(db, domain, exam)
    last = None if anew_as else await latest(db, domain, kind, who.name)
    before = {x["id"]: x for x in last["items"]} if last and last["version"] == exam["version"] else {}
    memo = {} if anew_as else await _grades(db, domain, kind, who=who)
    items = []
    answering, anew = 0.0, 0   # the seconds the questions the model was asked took, and their number: the pace
    for i, q in enumerate(exam["questions"]):
        found: list[dict] = []
        evidence = ""
        kept = False
        began = time.monotonic()
        try:
            with activity.working(domain, "learning", f"exam {i + 1}/{len(exam['questions'])}"
                                                      + ("" if who.name == GRAPH.name else f" ({who.name})")):
                found = await who.context(db, domain, q)
                evidence = _evidence(q, found, who)
                old = before.get(q["id"])
                kept = bool(old and old.get("evidence") == evidence and old.get("grader", GRADER) == GRADER)
                v = _kept(old, found) if kept else await _grade(domain, q, found, memo, who)
        except Exception as e:   # one question that can't be graded scores nothing; the sitting goes on
            print(f"[Exam] {domain}: {q['id']} not graded: {type(e).__name__}: {e}"[:300], flush=True)
            evidence = ""        # graded again next time
            v = Verdict(answer=f"Not graded ({type(e).__name__})")
        if evidence and not kept and (found or not who.cites):   # answered and graded anew, not kept or skipped
            answering, anew = answering + time.monotonic() - began, anew + 1
        cited = [found[n - 1] for n in v.facts]
        if not evidence and i + 1 >= 3 and all(not x["evidence"] for x in items):
            # Nothing graded so far: the model (or the graph) is out of reach, and a sitting of zeros would stand
            # in the scores and send research everywhere — 2026-11-07, the model killed for memory: 0/100, every
            # one of 30 questions "not graded (ConnectError)". Not stored; the next sitting measures.
            raise ExamError(f"The first {i + 1} questions could not be graded ({v.answer}) — the sitting is "
                            "called off, not scored")
        items.append({"id": q["id"], "core": q["core"], "tier": q.get("tier"), "question": q["question"],
                      "reference": q.get("answer", ""), "source": q.get("source"), "points": v.points,
                      "conflict": v.conflict, "answer": v.answer.strip(), "facts": [f["uid"] for f in cited],
                      "sources": len({s for f in cited for s in f.get("sources") or []}),
                      "well_sourced": any((f.get("evidence") or 0) >= 2 for f in cited), "evidence": evidence,
                      "shown": sum(len(who.text(f)) for f in found), "grader": GRADER,
                      **{k: q[k] for k in ("as_of", "changes") if k in q}})
    if (ungraded := sum(not x["evidence"] for x in items)) * 2 > len(items):
        raise ExamError(f"{ungraded} of {len(items)} questions could not be graded — the sitting is called off, "
                        "not scored")
    cores = []
    for n, question in enumerate(exam["cores"], start=1):
        mine = [x["points"] for x in items if x["core"] == n]
        score = round(100 * sum(mine) / (2 * len(mine))) if mine else None
        cores.append({"core": n, "question": question, "score": score, "status": _status(score)})
    apart = {key: await _sit_apart(db, domain, key, exam.get(key) or [], who,
                                   {x["id"]: x for x in last.get(key) or []} if before else {}) for key in APART}
    size = await who.size(db, domain)
    run = {"version": exam["version"], "score": round(100 * sum(x["points"] for x in items) / (2 * len(items))),
           "answered": sum(x["points"] == 2 for x in items), "partial": sum(x["points"] == 1 for x in items),
           "open": sum(x["points"] == 0 for x in items), "conflicts": sum(x["conflict"] for x in items),
           "total": len(items), "items": items, "cores": cores,
           "graph": size,
           "seconds": round(time.monotonic() - started), "n": time.time_ns(),   # n orders sittings
           "answering": round(answering, 1), "anew": anew,
           "grader": GRADER, **MODELS,
           **({"kind": kind} if kind != "exam" else {}), **({"answerer": who.name} if who.name != GRAPH.name else {}),
           **({"batch": batch} if batch else {}), **(anew_as or {}),
           **{key: sat for key, sat in apart.items() if sat}}
    return _ranged(await kgdb.insert_doc(db, domain, "ExamRun", run, RUN_JSON))


def start(db: ArcadeDB, domain: str, fresh: bool = False, kinds: tuple[str, ...] = ("practice", "exam")) -> bool:
    """Sittings in the background, one after the other (e.g. the baselines when a charter is confirmed). False if one
    is running."""
    if domain in _running:
        return False

    async def sit() -> None:
        for kind in kinds:
            try:
                run = await take(db, domain, fresh, kind)
                print(f"[Exam] {domain} {kind}: {run['score']}/100 ({run['answered']} answered, {run['open']} open)",
                      flush=True)
            except Exception as e:
                print(f"[Exam] {domain} {kind} failed: {type(e).__name__}: {e}", flush=True)

    task = asyncio.get_running_loop().create_task(sit())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True


# ── Every answerer at one sitting: the comparison ─────────────────────────

def _claim(domain: str, group: set[str]) -> None:
    """Hold the domain for several sittings in a row (`group`: what holds it — a comparison, a resit, a curve)."""
    if domain in _running:
        raise Busy(f"The exam of {domain} is being taken already")
    _running.add(domain)
    group.add(domain)


def _release(domain: str, group: set[str]) -> None:
    _running.discard(domain)
    group.discard(domain)


def comparing(domain: str) -> bool:
    return domain in _comparing


async def sit_all(db: ArcadeDB, domain: str, kind: str = "exam") -> dict:
    """Every answerer sits the set (`kind`) at one sitting — the graph first (it sets the exam again if the charter
    changed), then each baseline on the same version and the graph as it stands — then the comparison (comparison).
    One that can't sit (no report written since the set, the web search down) is recorded with why and the others go
    on; if the graph can't, there is nothing to compare with and no other sits. The domain is held throughout: no other
    sitting (a learning cycle's) runs in between. Busy while one runs."""
    _claim(domain, _comparing)
    try:
        return await _sit_all(db, domain, kind)
    finally:
        _release(domain, _comparing)


def _in_background(domain: str, group: set[str], work: Callable[[], Awaitable[str]], what: str) -> bool:
    """`work` in the background, the domain held (`group`) until it ends; it returns what to log. False if a sitting of
    the domain is running."""
    try:
        _claim(domain, group)
    except Busy:
        return False

    async def run() -> None:
        try:
            print(f"[Exam] {domain} {await work()}", flush=True)
        except Exception as e:
            print(f"[Exam] {domain} {what} failed: {type(e).__name__}: {e}", flush=True)
        finally:
            _release(domain, group)

    task = asyncio.get_running_loop().create_task(run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True


def start_all(db: ArcadeDB, domain: str, kind: str = "exam") -> bool:
    """sit_all in the background (an hour or more with a local model). False if a sitting of the domain is running."""
    async def work() -> str:
        c = await _sit_all(db, domain, kind)
        return f"{kind} compared: " + ", ".join(f"{a['answerer']} {a['score']}" for a in c["answerers"])
    return _in_background(domain, _comparing, work, f"{kind} comparison")


async def _sit_all(db: ArcadeDB, domain: str, kind: str) -> dict:
    record = {"kind": kind, "batch": str(time.time_ns()), "started_at": now(), "finished_at": None, "failed": {}}
    await _store(db, domain, COMPARED, record)
    try:
        for who in ANSWERERS.values():
            try:
                run = await _sit(db, domain, False, kind, who, record["batch"])
                print(f"[Exam] {domain} {kind} ({who.name}): {run['score']}/100", flush=True)
            except Exception as e:
                record["failed"][who.name] = f"{type(e).__name__}: {e}"[:300]
                print(f"[Exam] {domain} {kind} ({who.name}) did not sit: {record['failed'][who.name]}", flush=True)
                if who.name == GRAPH.name:
                    break
    finally:   # ended, if not as planned: "interrupted" is only for a KG that stopped during it
        record["finished_at"] = now()
        await _store(db, domain, COMPARED, record)
    return await comparison(db, domain)


def _score(points: list[int]) -> int | None:
    return round(100 * sum(points) / (2 * len(points))) if points else None


async def comparison(db: ArcadeDB, domain: str) -> dict | None:
    """The latest comparison (sit_all), None before the first: {kind, batch, started_at, finished_at, failed: {answerer:
    why it did not sit}, running, interrupted (the KG restarted during it), version, graph: {entities, facts} when it
    sat, answerers: [{answerer, version, score, score_range, answered, partial, open, conflicts, ungraded, total, shown:
    characters shown per question on average, seconds, abstention: on how many of the set's unanswerable questions it
    said the answer isn't known, premises: how many of its false premises it corrected or went along with — both apart
    from the score, None for a set without any}] in the order they sat,
    answer_model / grader_model: who wrote and who graded the answers, versus: [{answerer, graph_ahead, even,
    graph_behind, lead, lead_range}] — question by question, the graph's points against each baseline's on the same
    version, and its lead with a 95 % range — cores: [{core, question, scores: {answerer: score}}], tiers: [{tier,
    scores}]}."""
    doc = await _setting(db, domain, COMPARED)
    if not doc:
        return None
    record = doc["value"]
    runs = await kgdb.find_docs(db, domain, "ExamRun", RUN_JSON, "batch = :batch", order="n ASC", limit=50,
                                batch=record["batch"])
    sat = {r.get("answerer") or GRAPH.name: r for r in runs}
    graph = sat.get(GRAPH.name)
    first = graph or next(iter(sat.values()), None)
    versus = []
    if graph:
        mine = {x["id"]: x["points"] for x in graph["items"]}
        for name, r in sat.items():
            if name != GRAPH.name and r["version"] == graph["version"]:
                pairs = [(_page(x), mine[x["id"]], x["points"]) for x in r["items"] if x["id"] in mine]
                versus.append({"answerer": name, "graph_ahead": sum(g > b for _, g, b in pairs),
                               "even": sum(g == b for _, g, b in pairs), "graph_behind": sum(g < b for _, g, b in pairs),
                               **_lead(pairs)})

    def scores(test) -> dict[str, int | None]:
        return {name: _score([x["points"] for x in r["items"] if test(x)]) for name, r in sat.items()}

    tiers = [{"tier": t, "scores": scores(lambda x, t=t: x.get("tier") == t)} for t in TIERS]
    return {**record, "running": comparing(domain) and not record.get("finished_at"),
            "interrupted": not record.get("finished_at") and not comparing(domain),
            "version": first and first["version"], "graph": first and first["graph"],
            **{k: first and first.get(k) for k in MODELS},
            "answerers": [{"answerer": name, **{k: r.get(k) for k in ("version", "score", "answered", "partial", "open",
                                                                      "conflicts", "total", "seconds")},
                           "score_range": score_range(r["items"]),
                           **_counted_apart(r),
                           "ungraded": sum(not x.get("evidence") for x in r["items"]),
                           "shown": round(sum(x.get("shown") or 0 for x in r["items"]) / max(len(r["items"]), 1))}
                          for name, r in sat.items()],
            "versus": versus,
            "cores": [{"core": c["core"], "question": c["question"],
                       "scores": scores(lambda x, c=c: x["core"] == c["core"])} for c in (first or {}).get("cores", [])],
            "tiers": [t for t in tiers if any(s is not None for s in t["scores"].values())]}


def _span(r: list[int] | None, signed: bool = False) -> str:
    """A 95 % range as a table cell: "28 to 42", "-3 to +21" (`signed`), "–" when there is none."""
    if not r:
        return "–"
    return " to ".join(format(x, "+d" if signed else "d") for x in r)


def _by(c: dict) -> list[str]:
    """Who wrote the answers and who graded them, as Markdown lines — none when a sitting didn't record it."""
    if not ((wrote := c.get("answer_model")) and (graded := c.get("grader_model"))):
        return []
    return [f"Answers written by `{wrote}`, graded by `{graded}`." if graded != wrote else
            f"Answers written and graded by `{wrote}`, the same model (LLM_MODEL_GRADER sets another).", ""]


def markdown(c: dict | None) -> str:
    """A comparison as Markdown: what `./sovereign compare` prints."""
    if not c:
        return "No comparison yet: ./sovereign compare <domain> has every answerer sit the exam.\n"
    out = [f"## The {c['kind']}, every answerer at one sitting (started {c['started_at'][:16]})", ""]
    if c["running"]:
        out += ["Still running: these have sat so far.", ""]
    if c["interrupted"]:
        out += ["Interrupted (the KG stopped during it): these sat before it did.", ""]
    if c["graph"]:
        out += [f"Version {c['version']} of the set; the graph held {c['graph']['entities']:,} entities and "
                f"{c['graph']['facts']:,} facts.", ""]
    out += _by(c)
    out += ["| Answerer | Score | 95 % range | Answered | Partial | Open | Conflicts | Not graded | "
            "Characters shown per question |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    out += [f"| {a['answerer']} | {a['score']} | {_span(a.get('score_range'))} | {a['answered']} | {a['partial']} | "
            f"{a['open']} | {a['conflicts']} | {a['ungraded']} | {a['shown']:,} |" for a in c["answerers"]]
    if c["failed"]:
        out += ["", "Did not sit:", ""] + [f"- {name}: {why}" for name, why in c["failed"].items()]
    if c["versus"]:
        out += ["", "Question by question, the graph against each — its lead in points, with a 95 % range: one that "
                "spans 0 is no measured difference:", "",
                "| Against | Graph better | Even | Graph worse | Graph's lead | 95 % range |",
                "|---|---:|---:|---:|---:|---:|"]
        out += [f"| {v['answerer']} | {v['graph_ahead']} | {v['even']} | {v['graph_behind']} | "
                f"{'–' if v.get('lead') is None else format(v['lead'], '+d')} | "
                f"{_span(v.get('lead_range'), signed=True)} |" for v in c["versus"]]
    if any(a.get("abstention") for a in c["answerers"]):
        out += ["", "Apart from the score: the questions their sources say nobody knows the answer to yet. The right "
                "answer says so. An answerer shown nothing says that to every one of them, so read this beside its "
                "score, never alone:", "",
                "| Answerer | Said it isn't known | Gave an answer | Not graded |", "|---|---:|---:|---:|"]
        out += [f"| {a['answerer']} | {u['said_unknown']} | {u['total'] - u['said_unknown']} | {u['ungraded']} |"
                for a in c["answerers"] if (u := a.get("abstention"))]
    if any(a.get("premises") for a in c["answerers"]):
        out += ["", "Apart from the score too: the questions that take for granted something their source refutes. The "
                "right answer corrects it; one that only says the information is missing did neither:", "",
                "| Answerer | Corrected it | Went along with it | Neither | Not graded |", "|---|---:|---:|---:|---:|"]
        out += [f"| {a['answerer']} | {p['corrected']} | {p['misled']} | {p['total'] - p['corrected'] - p['misled']} | "
                f"{p['ungraded']} |" for a in c["answerers"] if (p := a.get("premises"))]
    names = [a["answerer"] for a in c["answerers"]]
    for title, rows in (("Core question", [(f"{r['core']}. {r['question']}", r["scores"]) for r in c["cores"]]),
                        ("Level", [(r["tier"], r["scores"]) for r in c["tiers"]])):
        if rows and names:
            out += ["", f"| {title} | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
            out += ["| " + label.replace("|", "\\|") + " | "
                    + " | ".join("–" if s.get(name) is None else str(s[name]) for name in names) + " |"
                    for label, s in rows]
    return "\n".join(out) + "\n"


# ── The same graph again: the exam's noise floor ───────────────────────────

def resitting(domain: str) -> bool:
    return domain in _resitting


async def resit(db: ArcadeDB, domain: str, kind: str = "exam", times: int = RESITS) -> dict:
    """The graph sits the set (`kind`) `times` times in a row, every answer and grade written anew, then how far the
    sittings lie apart (noise): what a score moves by with nothing learned. The domain is held throughout, so no other
    sitting runs in between. The sittings stay out of the graph's series — they measure the exam, not the graph.
    Busy while a sitting runs."""
    _enough(times)
    _claim(domain, _resitting)
    try:
        return await _resit(db, domain, kind, times)
    finally:
        _release(domain, _resitting)


def start_resit(db: ArcadeDB, domain: str, kind: str = "exam", times: int = RESITS) -> bool:
    """resit in the background (an hour or more with a local model). False if a sitting of the domain is running."""
    _enough(times)

    async def work() -> str:
        n = await _resit(db, domain, kind, times)
        return f"{kind} sat {len(n['sittings'])} times anew: " + ", ".join(str(s["score"]) for s in n["sittings"])
    return _in_background(domain, _resitting, work, f"{kind} resit")


def _enough(times: int) -> None:
    if times < 2:
        raise ExamError("A spread needs two sittings at least")


async def _resit(db: ArcadeDB, domain: str, kind: str, times: int) -> dict:
    record = {"kind": kind, "resit": str(time.time_ns()), "times": times, "started_at": now(), "finished_at": None,
              "stopped": ""}

    async def same() -> AsyncIterator[tuple[Answerer, dict]]:
        for _ in range(times):
            yield GRAPH, {"resit": record["resit"]}
    await in_a_row(db, domain, RESIT, record, same())
    return await noise(db, domain)


async def in_a_row(db: ArcadeDB, domain: str, key: str, record: dict,
                   sitters: AsyncIterator[tuple[Answerer, dict]]) -> None:
    """Sittings of one set (record["kind"]) one after the other, the domain already claimed: each of the `sitters`, with
    what marks its sitting, every answer and grade written anew. `record` is kept under the Setting `key`, with why
    they stopped early (`stopped`): one that failed — the sittings so far still tell — or a set that changed."""
    kind, n, version = record["kind"], 1, None
    await _store(db, domain, key, record)
    try:
        async for who, marks in sitters:
            run = await _sit(db, domain, False, kind, who, anew_as=marks)
            if version is not None and run["version"] != version:   # the charter changed: another set
                record["stopped"] = f"sitting {n}: the {kind} was set again (version {run['version']})"
                break
            version = run["version"]
            print(f"[Exam] {domain} {kind} sitting {n} anew: {run['score']}/100", flush=True)
            n += 1
    except Exception as e:   # the model or the graph out of reach
        record["stopped"] = f"sitting {n}: {type(e).__name__}: {e}"[:300]
    finally:   # ended, if not as planned: "interrupted" is only for a KG that stopped during it
        record["finished_at"] = now()
        await _store(db, domain, key, record)


async def sat_in_a_row(db: ArcadeDB, domain: str, key: str, mark: str,
                       group: set[str]) -> tuple[dict, list[dict]] | None:
    """The latest sittings in a row kept under `key` (in_a_row), None before the first: the record with `running`,
    `interrupted` (the KG restarted during it), the set's version, who graded and answered, and the `sittings` in the
    order they sat — and the sittings themselves, whole: those marked `mark`, of the first one's version."""
    doc = await _setting(db, domain, key)
    if not doc:
        return None
    record = doc["value"]
    runs = await kgdb.find_docs(db, domain, "ExamRun", RUN_JSON, f"`{mark}` = :p_{mark}", order="n ASC", limit=50,
                                **{f"p_{mark}": record[mark]})
    runs = [r for r in runs if r["version"] == runs[0]["version"]]
    first = runs[0] if runs else {}
    ended = bool(record.get("finished_at"))
    return {**record, "running": domain in group and not ended, "interrupted": not ended and domain not in group,
            "version": first.get("version"), **{k: first.get(k) for k in ("grader", *MODELS)},
            "sittings": [{**{k: r.get(k) for k in ("score", "answered", "partial", "open", "conflicts", "total", "graph",
                                                  "seconds")},
                          "score_range": score_range(r.get("items") or [])} for r in runs]}, runs


def _apart(runs: list[dict]) -> dict:
    """How far sittings of one set lie apart with nothing kept between them: their scores, the spread (highest minus
    lowest) and standard deviation — and, of the questions graded at every sitting, those that kept their points
    (`steady`) and those that moved: by the grader alone (`regraded`: the same answer to the letter, other points), by
    the answer (`rewritten`: other words from the same facts) or by the graph (`shown_apart`: other facts shown — it
    changed in between, not the exam). `same_answers`: answers the same to the letter each time; `ungraded`: questions
    not graded at one sitting or more; `graph_moved`: the graph's size changed between sittings. Fewer than two
    sittings: no spread (None)."""
    scores = [r["score"] for r in runs]
    counts = ("spread", "sd", "questions", "steady", "regraded", "rewritten", "shown_apart", "same_answers", "ungraded")
    if len(runs) < 2:
        return {"scores": scores, **dict.fromkeys(counts), "graph_moved": False}
    asked: dict[str, list[dict]] = {}
    for r in runs:
        for x in r.get("items") or []:
            asked.setdefault(x["id"], []).append(x)
    graded = [xs for xs in asked.values() if len(xs) == len(runs) and all(x.get("evidence") for x in xs)]

    def alike(xs: list[dict], key: str) -> bool:
        return len({x[key] for x in xs}) == 1

    moved = [xs for xs in graded if not alike(xs, "points")]
    regraded = sum(alike(xs, "answer") for xs in moved)
    rewritten = sum(not alike(xs, "answer") and alike(xs, "evidence") for xs in moved)
    return {"scores": scores, "spread": max(scores) - min(scores), "sd": round(statistics.stdev(scores), 1),
            "questions": len(asked), "steady": len(graded) - len(moved), "regraded": regraded, "rewritten": rewritten,
            "shown_apart": len(moved) - regraded - rewritten, "same_answers": sum(alike(xs, "answer") for xs in graded),
            "ungraded": len(asked) - len(graded),
            "graph_moved": len({json.dumps(r.get("graph"), sort_keys=True) for r in runs}) > 1}


async def noise(db: ArcadeDB, domain: str) -> dict | None:
    """The latest resit, None before the first: {kind, resit, times, started_at, finished_at, stopped: why it ended
    early, running, interrupted (the KG restarted during it), version, grader, answer_model, grader_model,
    sittings: [{score, score_range, answered, partial, open, conflicts, total, graph, seconds}] in the order they sat}
    and how far they lie apart (_apart). Only sittings of the first one's version: a resit stops at another."""
    found = await sat_in_a_row(db, domain, RESIT, "resit", _resitting)
    return {**found[0], **_apart(found[1])} if found else None


def noise_markdown(n: dict | None) -> str:
    """A resit as Markdown: what `./sovereign resit` prints."""
    if not n:
        return "No resit yet: ./sovereign resit <domain> has the graph sit the exam again and again.\n"
    sat = len(n["sittings"])
    of = "" if sat == n["times"] else f" of {n['times']} asked for"
    out = [f"## The {n['kind']}, sat {sat} times{of} anew by the same graph (started {n['started_at'][:16]})", ""]
    if n["running"]:
        out += ["Still running: these have sat so far.", ""]
    if n["interrupted"]:
        out += ["Interrupted (the KG stopped during it): these sat before it did.", ""]
    if n["stopped"]:
        out += [f"Stopped early, at {n['stopped']}", ""]
    if n["version"] is not None:
        out += [f"Version {n['version']} of the set. Every answer and grade written anew: nothing kept from a sitting "
                "before.", ""]
    out += _by(n)
    out += ["| Sitting | Score | 95 % range | Answered | Partial | Open | Facts in the graph |",
            "|---:|---:|---:|---:|---:|---:|---:|"]
    out += [f"| {k} | {s['score']} | {_span(s['score_range'])} | {s['answered']} | {s['partial']} | {s['open']} | "
            f"{s['graph']['facts']:,} |" for k, s in enumerate(n["sittings"], start=1)]
    if n["spread"] is None:
        return "\n".join(out + ["", "Fewer than two sittings: no spread to tell."]) + "\n"
    out += ["", f"With nothing learned in between, the score moved by {n['spread']} points (highest minus lowest; "
                f"standard deviation {n['sd']}). A change between two sittings no larger than this is within the "
                "exam's own noise.",
            "", f"Of {n['questions']} questions, {n['steady']} kept their points at every sitting. Of those that moved: "
                f"{n['regraded']} graded otherwise on the same answer (the grader alone), {n['rewritten']} answered "
                f"otherwise from the same facts, {n['shown_apart']} shown other facts. {n['same_answers']} answers came "
                "out the same to the letter each time."]
    if n["ungraded"]:
        out += ["", f"{n['ungraded']} not graded at one sitting or more, and left out of the counts above."]
    if n["graph_moved"]:
        out += ["", "The graph changed between sittings (research ingested meanwhile): part of the spread may be what "
                    "it learned."]
    return "\n".join(out) + "\n"


def floor(n: dict | None, run: dict | None, kind: str = "exam") -> dict | None:
    """What a score of `run`'s series moves by with nothing learned, from the latest resit (`n`, noise): {spread, sd,
    sittings, measured_at, graph_moved, version, grader}. None unless that resit sat the same set (`kind`, version)
    under the same grader — another grader moves the score by itself — with two sittings at least, and has ended:
    while it runs, its spread may still grow."""
    if not (n and run and n["kind"] == kind and n["spread"] is not None and not n["running"] and _comparable(n, run)):
        return None
    return {"spread": n["spread"], "sd": n["sd"], "sittings": len(n["sittings"]), "graph_moved": n["graph_moved"],
            "measured_at": n["finished_at"] or n["started_at"], "version": n["version"], "grader": n["grader"]}


def read_against(runs: list[dict], f: dict | None) -> list[dict]:
    """Sittings (history, oldest first), each with its `change`: the points it moved since the sitting before it, if
    that one is of the same series (else None) — and whether the change is `within_noise`: no larger than the floor's
    spread (`f`), so nothing it tells was learned. None where the floor doesn't hold: none measured, or of another set
    or grader."""
    out = []
    for i, r in enumerate(runs):
        change = r["score"] - runs[i - 1]["score"] if i and _comparable(runs[i - 1], r) else None
        within = abs(change) <= f["spread"] if change is not None and f and _comparable(f, r) else None
        out.append({**r, "change": change, "within_noise": within})
    return out


# ── Reading the results ────────────────────────────────────────────────────

async def _sittings(db: ArcadeDB, domain: str, kind: str, by: str, json_fields: tuple[str, ...],
                    limit: int) -> list[dict]:
    """One answerer's sittings of one set, newest first — its series: never a resit's or a curve's. The exam's
    sittings predate `kind`, the graph's `answerer`."""
    where = ("kind = 'practice'" if kind == "practice" else "kind IS NULL") + \
            (" AND answerer IS NULL" if by == GRAPH.name else " AND answerer = :answerer") + \
            " AND `resit` IS NULL AND `curve` IS NULL"
    return await kgdb.find_docs(db, domain, "ExamRun", json_fields, where, order="n DESC", limit=limit, answerer=by)


async def history(db: ArcadeDB, domain: str, limit: int = 60, kind: str = "exam", by: str = GRAPH.name) -> list[dict]:
    """Sittings, oldest first, without their answers: {uid, created_at, version, score, score_range, answered,
    partial, open, total, graph, grader, answer_model, grader_model} — the graph's unless another answerer is asked
    for (`by`). A sitting from before graders were recorded has the examiner's grader and no models."""
    rows = await _sittings(db, domain, kind, by, ("graph", "items", *APART), limit)
    keep = ("uid", "created_at", "version", "score", "answered", "partial", "open", "total", "graph", "grader",
            *MODELS)
    return [{**{k: r.get(k) for k in keep}, "grader": r.get("grader") or _graded_by(MODEL),
             "score_range": score_range(r.get("items") or []),
             **_counted_apart(r)} for r in reversed(rows)]


def _comparable(a: dict, b: dict) -> bool:
    """Two sittings whose scores tell a change in the graph: the same version, graded by the same grader — another
    grader moves the score with nothing learned. A sitting from before graders were recorded was graded by the
    examiner's model."""
    before = _graded_by(MODEL)
    return a["version"] == b["version"] and (a.get("grader") or before) == (b.get("grader") or before)


async def latest(db: ArcadeDB, domain: str, kind: str = "exam", by: str = GRAPH.name) -> dict | None:
    rows = await _sittings(db, domain, kind, by, RUN_JSON, 1)
    return _ranged(rows[0]) if rows else None


async def open_questions(db: ArcadeDB, domain: str, n: int = 8) -> list[str]:
    """The practice questions the graph could not answer at its latest practice sitting (then the half-answered):
    where research should go first. Never the exam's — research aimed at them would teach to the test."""
    return _open(await _practised(db, domain), n)


async def _practised(db: ArcadeDB, domain: str) -> list[dict]:
    """The latest practice sitting's items, if it sat the practice set as it stands — else none."""
    run, exam = await latest(db, domain, "practice"), await current(db, domain, "practice")
    return run["items"] if run and exam and run["version"] == exam["version"] else []


def _open(items: list[dict], n: int) -> list[str]:
    ranked = sorted((x for x in items if x["points"] < 2), key=lambda x: x["points"])
    return [x["question"] for x in ranked[:n]]


async def results(db: ArcadeDB, domain: str) -> dict | None:
    """The exam as an agent may read it (the Head's exam_results), None before the first sitting: the score with its
    95 % range and the one this version began with — whether the change between them is within the exam's own noise
    (`noise_floor`: what the score moved by with nothing learned, at the latest resit; None before one) — the counts,
    each core question's state — and nothing of the exam's
    own: none of its questions, no reference answer. The Head assigns research and stores findings: shown the exam's
    open questions it could research them, and shown what their sources say it could store the answers — the exam
    would steer what is learned. Where research should go (`open_questions`) and what the graph contradicts (`contradicted`, without what
    the source says) come from the practice set's latest sitting: none until it is sat as it stands."""
    run, runs = await latest(db, domain), await history(db, domain, 30)
    if not run:
        return None
    same = [r for r in runs if _comparable(r, run)]
    sat = await _practised(db, domain)
    f = floor(await noise(db, domain), run)
    first = same[0]["score"] if same else None
    return {"score": run["score"], "score_range": score_range(run.get("items") or []), "taken_at": run["created_at"],
            "first_score": first, "sittings": len(same),
            "noise_floor": {k: f[k] for k in ("spread", "sittings", "measured_at")} if f else None,
            "change_within_noise": abs(run["score"] - first) <= f["spread"] if f and len(same) > 1 else None,
            "answered": run["answered"], "partial": run["partial"], "open": run["open"],
            "conflicts": run.get("conflicts") or 0,
            **_counted_apart(run),   # counts only, as for the score
            "cores": [{k: c[k] for k in ("question", "score", "status")} for c in run["cores"]],
            "open_questions": _open(sat, 10),
            "contradicted": [{"question": x["question"], "graph_says": x["answer"]}
                             for x in sat if x.get("conflict")][:5]}


async def line(db: ArcadeDB, domain: str) -> str:
    """The exam for a briefing: the latest score with its 95 % range, and the one before it in the same exam."""
    runs = await history(db, domain, 2)
    if not runs:
        return ""
    last = runs[-1]
    before = runs[-2] if len(runs) > 1 and _comparable(runs[-2], last) else None
    change = f" (was {before['score']})" if before else ""
    span = f", 95 % range {_span(last['score_range'])}" if last.get("score_range") else ""
    a = last.get("abstention")
    unknown = (f"; apart from the score, it said the answer isn't known on {a['said_unknown']} of {a['total']} questions "
               "their sources call open") if a and a["total"] else ""
    p = last.get("premises")
    premise = (f"; of {p['total']} questions resting on a false premise, it corrected {p['corrected']} and went along "
               f"with {p['misled']}") if p and p["total"] else ""
    return (f"EXAM (the research charter's questions, answered from the graph alone): {last['score']}/100{change}"
            f"{span} — {last['answered']} of {last['total']} answered, {last['open']} open{unknown}{premise}")
