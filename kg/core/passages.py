"""Passages: the pages the graph was built from, cut into short pieces and embedded, for plain RAG. It sits the exam
beside the graph (core/exam.py; docs/roadmap.md, Phase I · I2): what the graph's structure adds over the same pages.

    cut     a page's text as the model reads it (kg.readable): paragraphs, a long one split on its sentences, joined
            up to PASSAGE_CHARS
    index   lazily, at a sitting: the pages read since the last one are cut (embedded in batches). Ingest is untouched
    search  the passages closest to a question, searched by the same texts as the graph (kg.search_vectors), closest
            first, up to a budget of characters: the last one is cut to fit
    rank    the same for pages read just now and never stored (the exam's live search); texts searched by many
            questions (one-shot reports) are embedded once (embedded) and scored per question (score)
"""

import math
import re

from core import activity, kg
from core import database as kgdb
from core.database import ArcadeDB
from core.embeddings import embed

PASSAGE_CHARS = 600   # about a paragraph
BATCH = 32            # passages embedded per request
NEIGHBORS = 20        # passages asked per search text: more than a budget of the graph's facts fills


def cut(text: str) -> list[str]:
    """A page → its passages, each at most PASSAGE_CHARS: paragraphs joined while they fit, a longer one split on its
    sentences (a sentence longer still, on characters)."""
    pieces: list[str] = []
    for para in re.split(r"\n\s*\n", kg.readable(text)):
        para = " ".join(para.split())
        if len(para) <= PASSAGE_CHARS:
            pieces += [para] if para else []
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", para):
            pieces += [sentence[i:i + PASSAGE_CHARS] for i in range(0, len(sentence), PASSAGE_CHARS)]
    out, current = [], ""
    for piece in pieces:
        if current and len(current) + 1 + len(piece) > PASSAGE_CHARS:
            out.append(current)
            current = ""
        current = f"{current} {piece}" if current else piece
    return out + ([current] if current else [])


async def index(db: ArcadeDB, domain: str) -> int:
    """Cut and embed the pages not cut yet. How many pages were cut."""
    if not await db.exists(domain):
        return 0
    todo = await kgdb.pages_to_cut(db, domain)
    for i in range(0, len(todo), 20):
        with activity.working(domain, "learning", f"plain RAG: cutting pages {i + 1}-{min(i + 20, len(todo))} "
                                                  f"of {len(todo)}"):
            for page in await kgdb.episode_texts(db, domain, todo[i:i + 20]):
                texts = cut(page.get("content") or "")
                vectors = [v for k in range(0, len(texts), BATCH) for v in await embed(texts[k:k + BATCH])]
                await kgdb.set_passages(db, domain, page["uid"], [
                    {"uid": f"{page['uid']}:p{n}", "text": t, "embedding": v}
                    for n, (t, v) in enumerate(zip(texts, vectors))])
    return len(todo)


def fill(hits: list[list[dict]], budget: int) -> list[dict]:
    """The passages of several searches, each once at its best similarity, closest first, while `budget` characters
    last: the last one cut to fit at a word. Each with its page as `sources`."""
    best: dict[str, dict] = {}
    for h in (h for found in hits for h in found):
        if h["uid"] not in best or h["similarity"] > best[h["uid"]]["similarity"]:
            best[h["uid"]] = h
    shown, left = [], budget
    for h in sorted(best.values(), key=lambda h: -h["similarity"]):
        text = h["text"]
        if len(text) > left:   # up to the last whole word that fits (a word with no space before it: cut in it)
            text = text[:left + 1].rsplit(" ", 1)[0] if " " in text[:left + 1] else text[:left]
        if not text:
            break
        shown.append({**h, "text": text, "sources": [h["episode"]]})
        left -= len(text)
        if left <= 0 or text != h["text"]:
            break
    return shown


def _cosine(a: list[float], b: list[float]) -> float:
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b)) / norm if norm else 0.0


async def embedded(pieces: list[dict]) -> list[dict]:
    """Passages that are not stored ({uid, episode, text}) with their `embedding`: embedded once, searched by many
    questions (score)."""
    texts = [p["text"] for p in pieces]
    vectors = [v for k in range(0, len(texts), BATCH) for v in await embed(texts[k:k + BATCH])]
    return [{**p, "embedding": v} for p, v in zip(pieces, vectors)]


def score(vectors: list[list[float]], pieces: list[dict]) -> list[list[dict]]:
    """Per search vector, each embedded passage (embedded()) with its similarity to it, as search_passages gives
    stored ones — for fill()."""
    return [[{**{k: x for k, x in p.items() if k != "embedding"}, "similarity": round(_cosine(v, p["embedding"]), 4)}
             for p in pieces] for v in vectors]


async def rank(vectors: list[list[float]], pieces: list[dict]) -> list[list[dict]]:
    """The same for passages embedded just now (pages read just now: the exam's live search)."""
    return score(vectors, await embedded(pieces))


async def search(db: ArcadeDB, domain: str, question: str, budget: int) -> list[dict]:
    """The passages closest to the question, up to `budget` characters: {uid, episode, text, similarity, sources}."""
    if budget <= 0:
        return []
    vectors = await kg.search_vectors(db, domain, question)
    return fill([await kgdb.search_passages(db, domain, v, NEIGHBORS) for v in vectors], budget)
