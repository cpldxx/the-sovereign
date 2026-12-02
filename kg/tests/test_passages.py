"""Passages (core/passages.py): the pages the graph was built from, cut and embedded for plain RAG, the exam's
baseline — each page cut once, the closest passages shown up to a budget of characters. The embedding model is stood
in; the db test uses a throwaway database (conftest.scratch)."""

import pytest

from core import passages
from core import database as kgdb

SENTENCE = "Lecanemab slowed decline by 27% over 18 months in the Clarity AD trial. "   # 72 characters


def test_a_page_is_cut_into_passages_that_keep_its_text_and_drop_its_menus():
    page = ("[Home](/) [News](/news)\n\nAlzheimer's treatments.\n\nAn overview.\n\n" + SENTENCE * 20 + "\n\n"
            + "x" * 1300)
    cut = passages.cut(page)
    assert all(len(p) <= passages.PASSAGE_CHARS for p in cut)
    assert cut[0].startswith("Alzheimer's treatments. An overview. Lecanemab")   # short paragraphs joined, menu out
    assert "Home" not in " ".join(cut)
    # Nothing lost: every sentence is in a passage whole; an unbroken run of 1300 characters is cut on characters.
    assert sum(p.count("Clarity AD trial.") for p in cut) == 20
    assert "".join(p for p in cut if set(p) == {"x"}) == "x" * 1300
    assert passages.cut("") == [] and passages.cut("[Home](/)") == []


def test_the_closest_passages_fill_the_budget_each_once_the_last_cut_at_a_word():
    a = {"uid": "ep1:p0", "episode": "ep1", "text": "Lecanemab is an antibody against amyloid beta.", "similarity": 0.7}
    b = {"uid": "ep2:p4", "episode": "ep2", "text": "It slowed decline by 27% over 18 months.", "similarity": 0.6}
    c = {"uid": "ep3:p1", "episode": "ep3", "text": "Unrelated passage about something else.", "similarity": 0.2}
    # Two searches found a; the second at a better similarity, which ranks it.
    shown = passages.fill([[b, {**a, "similarity": 0.5}, c], [{**a, "similarity": 0.9}]], len(a["text"]) + 20)
    assert [p["uid"] for p in shown] == ["ep1:p0", "ep2:p4"]
    assert shown[0]["similarity"] == 0.9 and shown[0]["sources"] == ["ep1"] and shown[0]["text"] == a["text"]
    assert shown[1]["text"] == "It slowed decline by"                       # 20 characters left: cut at a word
    assert sum(len(p["text"]) for p in shown) <= len(a["text"]) + 20
    assert passages.fill([[a, b, c]], 10_000) == [{**p, "sources": [p["episode"]]} for p in (a, b, c)]
    assert passages.fill([[a]], 0) == []


async def test_only_pages_not_cut_yet_are_cut_and_embedded_in_batches(monkeypatch):
    class DB:
        async def exists(self, d):
            return True
    stored, batches = {}, []

    async def pages_to_cut(db, d):
        return ["ep1", "ep2"]

    async def episode_texts(db, d, uids):
        return [{"uid": "ep1", "content": "\n\n".join([SENTENCE * 8] * 6)}, {"uid": "ep2", "content": ""}]

    async def embed(texts):
        batches.append(len(texts))
        return [[float(len(t))] for t in texts]

    async def set_passages(db, d, episode, rows):
        stored[episode] = rows
    monkeypatch.setattr(passages.kgdb, "pages_to_cut", pages_to_cut)
    monkeypatch.setattr(passages.kgdb, "episode_texts", episode_texts)
    monkeypatch.setattr(passages.kgdb, "set_passages", set_passages)
    monkeypatch.setattr(passages, "embed", embed)
    monkeypatch.setattr(passages, "BATCH", 4)

    assert await passages.index(DB(), "d") == 2
    assert [p["uid"] for p in stored["ep1"]] == [f"ep1:p{n}" for n in range(6)]
    assert all(p["embedding"] == [float(len(p["text"]))] for p in stored["ep1"])
    assert batches == [4, 2]
    assert stored["ep2"] == []                    # an empty page counts as cut, with no passage


async def test_passages_of_pages_read_just_now_are_ranked_like_stored_ones(monkeypatch):
    async def embed(texts):
        return [[1.0, 0.0] if "antibody" in t else [0.0, 2.0] for t in texts]
    monkeypatch.setattr(passages, "embed", embed)
    pieces = [{"uid": "u#p0", "episode": "u", "text": "Lecanemab is an antibody."},
              {"uid": "u#p1", "episode": "u", "text": "Visiting hours run from nine to five."}]
    ranked = await passages.rank([[2.0, 0.0], [1.0, 1.0], [0.0, 0.0]], pieces)   # one hit list per search vector
    assert [[p["similarity"] for p in hits] for hits in ranked] == [[1.0, 0.0], [0.7071, 0.7071], [0.0, 0.0]]
    assert [p["uid"] for p in passages.fill(ranked, 100)] == ["u#p0", "u#p1"]


async def test_a_question_the_graph_shows_nothing_on_is_shown_no_passage(monkeypatch):
    async def never(*a):
        raise AssertionError("no budget, no search")
    monkeypatch.setattr(passages.kg, "search_vectors", never)
    assert await passages.search(None, "d", "Which drug was approved?", 0) == []


@pytest.mark.db
async def test_pages_are_cut_once_and_their_closest_passages_found(scratch, monkeypatch):
    db, d = scratch
    topic = {"Lecanemab": [1.0, 0.0, 0.0], "Tau": [0.0, 1.0, 0.0]}

    async def embed(texts):
        return [next((v for word, v in topic.items() if word in t), [0.0, 0.0, 1.0]) for t in texts]

    async def search_vectors(db, d, question):
        return await embed([question])
    monkeypatch.setattr(passages, "embed", embed)
    monkeypatch.setattr(passages.kg, "search_vectors", search_vectors)
    await kgdb.create_episode(db, d, {"uid": "ep_a", "source": "https://a.example", "content": SENTENCE}, "done")
    await kgdb.create_episode(db, d, {"uid": "ep_b", "source": "https://b.example",
                                      "content": "Tau tangles spread through the cortex."}, "done")
    await kgdb.create_episode(db, d, {"uid": "ep_c", "source": "https://c.example", "content": "Tau, unread."},
                              "pending")

    assert await passages.index(db, d) == 2       # an unfinished read is not cut
    assert await passages.index(db, d) == 0       # nor a page cut already
    shown = await passages.search(db, d, "What did Lecanemab do?", 1000)
    assert shown[0]["uid"] == "ep_a:p0" and shown[0]["text"] == SENTENCE.strip() and shown[0]["sources"] == ["ep_a"]
    assert {p["episode"] for p in shown} <= {"ep_a", "ep_b"}
