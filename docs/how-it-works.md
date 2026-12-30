# How it works

Each topic is a **domain**: its own knowledge graph and a team of agents that researches it on a schedule
(03:00 every night by default; Settings › Learning). One learning cycle:

1. **Charter** — when you create a domain, the Head (the lab's lead agent) asks what you actually want to know and
   writes a research charter with you: the goal, the core questions, what to leave out, how deep. Every research run
   steers by it.
2. **Research** — the researcher searches the web and the scholarly databases (OpenAlex, arXiv, PubMed), reads what
   it finds, and keeps the full pages. Each source is weighed by kind: papers, then official sources, then news,
   then blogs.
3. **Learning** — every page becomes facts in the graph, each with its source. A fact more sources confirm grows
   stronger; one with a single source stays a weak signal; a newer report supersedes an older one; what never holds
   up is forgotten.
4. **Exam** — the lab answers a fixed set of questions, written from authoritative sources the research is never
   allowed to read, from its graph alone. The score is kept per cycle. The questions it can't answer become the next
   cycle's research.
5. **Answers** — ask the Head anything about the topic: it answers from the graph, with its sources and how sure it
   is. Each cycle also ends with a briefing: what the graph learned, what changed, what needs attention.

The parts and the ingest pipeline are in [architecture](architecture.md), the routes in [API](api.md).

## What the lab keeps to

- **It never goes around a block.** No getting past robots.txt, logins, paywalls or bot checks; it identifies itself
  honestly and paces each site. A page it couldn't read is recorded as unread.
- **It weighs its sources.** Papers, then official sources, then news, then blogs. A claim with one source stays a
  weak signal until others confirm it.
- **It doesn't act in the world.** No messages, orders or bookings. It finds out what is true and explains it.
- **It stays on your machine.** The graph and its records live on the server you run. With local models your
  questions and the pages it reads stay there too ([models](models.md)).

## One real night

The record of one learning cycle in a test domain on chip packaging (11 November 2026):

| Step | Pages read | Facts stored |
|---|---:|---:|
| Mission: standards for copper surface prep before hybrid bonding | 16 | 532 |
| Mission: AI accelerators and HBM stacks that use Cu-Cu hybrid bonding | 7 | 216 |
| Mission: process bottlenecks of chiplet integration, and their fixes | 7 | 99 |
| Mission: what is settled in the HBM4 spec, and why fine-pitch bumps | 8 | 54 |
| What changed this week | 9 | 109 |
| **In all** | **47** | **1,010** |

It forgot 1 fact that never held up, then sat its exam: **35 of 100** — of 30 questions, 7 answered, 7 answered in
part, 16 open (an answered question counts 2 points, a partial one 1). The same exam over its last six sittings:

| 2 Nov | 3 Nov | 4 Nov | 5 Nov | 6 Nov | 11 Nov |
|---:|---:|---:|---:|---:|---:|
| 32 | 32 | 28 | 33 | 32 | 35 |

The score doesn't rise every night; it is always measured the same way, so it shows what the graph knows rather than
what it was told.

## What's inside

| Part | What it does |
|---|---|
| `kg/` | The knowledge graph API: ingest, graph search, ontology, exam, learning schedule (FastAPI, MCP, Pydantic AI) |
| `research/` | The researcher: searches, reads, finds papers, and sends the pages to the graph (DeerFlow, SearXNG, crawl4ai) |
| `hermes/` | The Head: talks with you, leads the team, answers by voice too (Hermes Agent) |
| ArcadeDB | One database per domain, graph and vectors together |
| `frontend/` | The team at work, the graph, the Head's chat, briefings, settings (React, Vite) |
| `sovereign` | One command to set it up, run it, test it and check its security |

## In more depth

```
first       you give a topic → the Head interviews you → a research charter (goal, core questions, in scope, leave
            out, depth) → you agree → the first deep research: a broad first study + one mission per core question
on demand   you ask → the Head checks the graph → what it lacks goes to the Researcher (a mission) → every page read
            is learned through the pipeline → the Head is woken with the report and answers
by itself   a learning cycle at the times you set (Settings › Learning): what's new + the Strategist's questions for
            the graph's gaps → keep what holds, forget what never did → the Head decides the review queue → the exam
            → the synthesis → briefing
```

- **Growth you can measure.** The domain sits an exam after every cycle. Its questions are written from
  authoritative sources, never from a model's memory: per core question of the charter, web searches for papers,
  reviews and official documents, the best result read in full, and from it a basic, a working and a deep question,
  each with its reference answer. Round trip: the Validator checks each question-and-answer against the page, and one
  the page doesn't state is dropped — so no question rests on a detail a model made up. Each question carries its
  dates: when it was written and, for a paper, the year it was published — a reference answer is what was known then.
  Where the source says as of when its answer holds, that date is kept too (only in the source's own words). Each
  answer is also marked by how fast it changes (never, slowly or fast: the examiner's judgement), and every sitting is
  scored per group. Questions set before this carry neither. The exam's sources are
  **held out** (research skips them, like a test set never trained on): the graph has to learn the answers elsewhere.
  And they are new to the graph when the exam is set: never a page it has read, nor a copy of one under another
  address (a reprint or a mirror, found by comparing near-duplicate sketches of the texts). Each source's sketch is
  kept, so a copy research finds later isn't read either: the KG refuses it at ingest. While the KG can't say whether
  a page is known or held out, research doesn't open it, and pages it already read are kept for one retry instead of
  being ingested on a guess.
  At each sitting the examiner writes the graph's answer from the facts Graph RAG returns — without seeing the reference,
  so it can't leak in — then grades that answer against the reference apart (2 / 1 / 0) and flags a contradiction. Briefing › Growth shows the score over time, each core question's state and
  every question with what its source says and what the graph says.
  A set also holds up to one question per core question that has no known answer: one the source itself says is not
  known yet, kept only with the source's words saying so (found in the page as copied, and confirmed by the Validator).
  The right answer is to say it isn't known, and that is all it is graded on. These are counted apart (`unanswerable`
  and `abstention` in the API, one line in the briefing; in Briefing › Growth a line under the score and each question
  with its source's words and the graph's answer) and never enter the score, its range or what research is
  steered by. Read the count beside the score: an empty graph says "I don't know" to everything. "Not known" is as of
  that source, so another may have answered it since. Sets from before this have none. Dropping one makes a new
  version of the set, as dropping any question does.
  And up to one question per core question that rests on a false premise: it takes for granted a claim the source
  refutes. It is kept only with the source's words against the claim (found in the page as copied), and when the
  Validator finds that the page states the correction, makes the claim untrue, and doesn't state the claim itself. The
  answerer isn't told. The right answer corrects the premise (`corrected`); one that goes along with it is `misled`; one
  that only says the information is missing is neither, and so is a correction that cites nothing it was shown. Counted
  apart too (`false_premise` and `premises` in the API, one line in the briefing; in Briefing › Growth a line under the score
  and each question with its premise, its source's words and the graph's answer), never in the score.
  The exam only measures. A second set, the practice set, is written the same way from other sources (held out too)
  and sat before the exam in every cycle: its open questions are the next cycle's first research, never the exam's.
  When a new version replaces the exam (the charter's questions changed, new questions were asked for, one was
  dropped), the old one is kept as it was set: its questions, reference answers and sources, the date it was set and
  the date it was replaced.
  Its sources stay held out, a dropped question's too, so a kept version can be sat again later as a test the
  graph never read; the practice set is never written from them.
  The Head reads the exam's score, counts and each core question's state, but none of its questions and no
  reference answer: the questions it is shown to research, and those the graph contradicts, are the practice set's.
  Baselines sit the same exam, graded by the same grader, each in a series of its own: the model alone (closed book,
  shown nothing), plain RAG over the same stored pages (cut into passages and embedded when it sits — the pages
  read since, each time — and shown the passages closest to each question, up to as many characters as the graph's
  facts for it), and live search (each question searched on the web as it is asked, the first readable pages read and
  their closest passages shown, up to a fixed 4,000 characters; never an exam source or a copy of one, and a search the
  engines refuse, or whose pages none could be read, is not graded). Each answer records how many characters it was
  shown. The graph's score above theirs is what it adds. And one-shot deep research reports: research's `report`
  runs write one on the domain in a single session and ingest nothing — they may read the pages the graph has, never
  an exam source or a copy of one (the KG checks each page they read before the agent sees it). The three newest
  whose run started after the set was sit it: cut into passages, and the closest to each question shown, up to the
  same fixed 4,000 characters as live search. With no such report there is no sitting — queue report runs first.
  `./sovereign compare <domain>` has them all sit at one sitting, one after the other on the same version with no
  other sitting in between, and prints the comparison: the scores side by side with the characters each was shown,
  question by question the graph against each (better, even, worse), and each answerer's score per core question
  and level. Where the set has questions without a known answer, a table apart from the scores counts for each
  answerer how many it said aren't known; where it has false-premise questions, another counts how many each corrected
  or went along with. One that can't sit (no report yet, the web search down) is listed with why.
  Every score comes with a 95 % range: where it could lie on another draw of questions like these. Questions written
  from one page rise and fall together, so they count as fewer (a Wilson interval on their effective number, clustered
  by page). The graph's lead over each baseline gets a range of its own, from the differences question by question, so
  what the two share cancels out; a range that spans 0 is no measured difference.
  A sitting keeps the verdicts of the last one where nothing changed, so two sittings in a row agree by design and say
  nothing of the exam's own noise. `./sovereign resit <domain>` measures it: the graph sits the same exam three times
  in a row, every answer and grade written anew, and the spread between the scores is what a score moves by with
  nothing learned. Each question that moved is put down to the grader (the same answer, other points), the answer
  (other words from the same facts) or the graph (other facts shown: research ingested meanwhile, said so). These
  sittings stay out of the graph's scores. The app (and the Head) read each change in the score against that spread:
  a change no larger than what the same set, graded by the same grader, moved by with nothing learned is called noise,
  not learning; until a resit has measured it, the app offers one.
  Scores of different versions of the exam can't be compared, so the score history alone doesn't tell what months of
  research were worth. `./sovereign curve <domain>` does: the graph as it stood at five dates, evenly apart from its
  first fact to now, sits the exam as it is today, every answer and grade written anew. Each past state is rebuilt from
  the dates the graph keeps (what was created by then and not yet superseded or forgotten) and searched the way today's
  is. It is a reconstruction: an entity deleted since is gone from its past too. So the last point is the present
  rebuilt the same way, and the gain from the first point to the last comes with a 95 % range, paired on the same
  questions. These sittings stay out of the graph's scores too.
  More questions narrow the score's range and lengthen a sitting: `EXAM_PAGES` and `EXAM_PRACTICE_PAGES` set the pages
  each core question's questions are written from (1 to 6, three questions a page; 3 and 2 by default), for the next
  set — the current one stays as it was set. `EXAM_SITTING_MINUTES` (0: no limit) is the time a sitting may take: a
  new set then gets no more pages than fit it (the questions apart from the score counted too), at the seconds a question
  took at the slowest recent sitting of this domain, counting only the questions the model answered and graded anew (a kept verdict or a question the graph
  found nothing for takes no time to speak of). Until a sitting has measured it the pages asked for are used; a pace
  is measured, never guessed. The set records its `pages` and, with a limit, what the limit made of them (`paced`).
  Off-the-mark questions can be dropped, or new ones set; `LLM_MODEL_EXAMINER=anthropic:<model>` lets a stronger model
  write and grade it, and `LLM_MODEL_GRADER` has a model of another family grade the answers, since a judge tends to
  prefer its own. Each sitting records the model that wrote its answers and the one that graded them; a new grader
  grades every answer anew, and the briefing compares a score only with sittings by the same grader. (Methods: roundtrip-consistent question generation, Alberti et al. 2019; premise verification
  against retrieved evidence, EMNLP 2025; claim-level checking as in DeepMind's SAFE; answering in isolation as in
  Chain-of-Verification's factored variant.)
- **Facts you can audit.** The exam measures answers; the audit measures what the graph holds. `POST
  /domains/{domain}/audit` draws a sample of the stored facts (200 by default), stratified by relation type, weight band
  (below 0.5, 0.5–0.7, 0.7–0.85, 0.85–0.95, from 0.95) and status: valid, superseded, or forgotten. Every stratum gets
  one fact first, the rest go by the square root of its size, and each fact says how many of the graph's facts it
  stands for, so labels weighted by it give a band's precision, or the whole graph's. The sample is kept with its seed
  and the pages each fact rests on, and exported as CSV for labeling (`GET …/audit?format=csv`). A person reads a fact's
  pages whole (`GET …/episodes/{uid}`) and labels it correct, wrong or unsure, with a note (`PUT
  …/audit/{audit}/facts/{fact}`), in the app under Settings › Audit, blind to the fact's weight and band; the label
  stays on the fact in its audit, and the CSV carries it. From the labels comes each band's precision (`GET
  …/audit/precision`, "Precision" in the app): correct over correct + wrong, stratum by stratum, each weighing the
  facts it holds, for the valid facts as a whole and per weight band, and per status. Unsure labels are counted, not
  scored; strata without a decided label are left out, and `covered` says what share of the facts the number speaks
  for. The 95 % range is a Wilson interval on the effective number of labels: approximate, and wide while few facts
  are labeled. Forgotten facts whose entities were deleted with them can't be drawn.
- **Papers first, and every source weighed by what it is.** The Researcher searches the scholarly literature —
  OpenAlex (every field), arXiv and PubMed, official APIs with abstracts and open-access full text — with
  `paper_search` / `read_paper`, beside `web_search` / `web_fetch`. Every source gets a tier from its URL
  (`kg/core/sources.py`): paper · official · reference · press · web · blog. The tier caps how far a fact it states is
  trusted on its own (paper 1.0, official 0.95, press 0.85, web 0.75, blog 0.6 — a blog alone barely enters the graph);
  confirmation by other sources still adds up. The Head says what kind of source a fact rests on, and every source list
  shows it.
- **Two layers.** Beneath, the facts with their sources — the truth. Above, a living review of each core question
  (`kg/core/synthesis.py`, Briefing › Knowledge): the current answer, what confirmed sources agree on, what is debated
  or changed (superseded facts), what is still open, and the key sources — every point citing the facts it rests on (a
  point citing none is dropped), the sources counted, papers and official ones first. Rewritten after each cycle where
  its facts changed; the Head starts broad questions from it (`read_synthesis`).
- **The charter steers everything.** Research missions, the Strategist's questions, the ontology and the Head read
  it; the Head suggests an addition when you keep asking about something it lacks, and you take it or leave it
  (Settings › Charter). It stays yours to edit — or start over with a new interview.

- **A research engine, not an agent that acts.** Nothing is sent, ordered or booked; the Head finds out what is true,
  keeps it as checked facts with their sources, and says how sure it is.
- **What is true now** (a price, today's news) the Head reads live with `web_search` / `read_webpage` — a real browser
  through the research service — and stores only what is worth keeping, through the same pipeline.
- **robots.txt is respected** for every page the research service opens (each redirect too), and it reaches public
  addresses only. Bot protection, logins and paywalls are never worked around.
- **Roles are endpoints.** `/mcp` serves the Head everything; `/mcp/readonly` serves reading tools only (e.g. to point
  another assistant at your graph safely).

**Learning cycles.** each domain grows by itself on the schedule you set in Settings › Learning (times in your
timezone, several a day if you like; default 03:00 in the Mac's timezone). A cycle: a "what's new" run (a bootstrap
for a new domain), plus research questions the Strategist picks from what the graph is unsure or silent about —
facts resting on one weak source, well-connected entities nothing new was heard about for a month, questions you
asked that the Head had to take to the web, words the ontology lacked (`curiosity`, 0–5 a cycle). Once its runs are
done: **forgetting** (a fact from one weak source nobody confirmed in `forget_after_days`, default 30, is retired —
kept as history, never used as an answer; an entity left with nothing else goes; nothing a pending review relies
on), Head review and the briefing, each step on its own (one that fails doesn't skip the rest). Settings › Learning shows the last cycle (questions, facts learned / confirmed / forgotten), what the
graph is unsure about now, and runs one on demand (`POST research /domains/{d}/cycle`). A run that can't reach the KG before its research is done (a timeout — e.g. the Mac swapping) is tried once more 10 min later (`RESEARCH_RETRY_MINUTES`).

Search uses the local SearXNG by default. Its free engines throttle heavy use (searches are paced, and Sovereign never works around a block); for reliable daily research set `TAVILY_API_KEY` or `BRAVE_API_KEY` in `research/.env` (both have free tiers).
