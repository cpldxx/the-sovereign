# Roadmap

What has been built, phase by phase, and what comes next.

## ✅ Phase 1 — Foundation
Core schema, ingest pipeline with batch LLM calls, domain templates, OpenHands integration.

## ✅ Phase 2 — Platform Reset (+ Phase A/B)
- Repo split into `kg/`, `hermes/`, `frontend/`
- SurrealDB → ArcadeDB (one database per domain, real edge types)
- Vector search + Graph RAG query
- Ontology enforced in code; ontology API
- MCP adapter; Head Agent on Hermes, connected over MCP
- Pydantic AI 2.x
- New frontend: graph + streaming Head Agent chat (with voice) + ingest + search + ontology
- LLM unification: qwen3.6:35b, thinking off, Claude via env (ontology 164 s → 17 s, Head 60–240 s → 17 s)
- Neuron KG: entities, weighted facts with history, episodes, entity resolution, Head review queue

## ✅ Phase C — DeerFlow collection
- `research/`: DeerFlow (embedded) with SearXNG search and a Sovereign fetch tool (robots.txt, per-site pacing, crawl4ai rendering)
- Bootstrap: research → ontology derived from the pages read → pages ingested as the first episodes
- Nightly "what's new" runs; Head-assigned missions through MCP; the raw pages are ingested, never the LLM report
- Unreadable pages (blocked, paywalled, robots.txt) are recorded, never bypassed

## ✅ Phase D — Observability + daily report
- LangFuse traces every LLM call (KG agents, Hermes, DeerFlow) with tokens and latency; every ingest reports per-stage timings
- Ingest keeps more of what it extracts: amounts/dates never become entities, reverse/variant relations are normalized in code (`manufactured_by` → `manufactures`, swapped), facts about dropped values stay as states; what the ontology can't hold is counted and reported
- Nightly: research → stale entity summaries rewritten → daily report (UI tab, read aloud, Head Agent `daily_report` tool)
- Judging agents (Validator, Resolver, Linker) run at a low temperature for consistent decisions; research no longer hangs on parallel searches

## ✅ Phase E — The team
- Roles as MCP endpoints (`/mcp`, `/mcp/readonly`); the Head leads its team over a queue and threads
- Learning cycles on your schedule: what's new + the graph's own open questions, then forgetting what never held up
- (2026-10-25) The acting layer — actions, playbooks, live-data sensors and their sandbox — was removed: the
  Sovereign is a research engine. It is in the git history (commit 42729ee and earlier) if it is ever wanted back

## ✅ Phase F — Voice
- Local speech in and out (Whisper on the GPU, macOS voices; Hermes TTS providers optional), hands-free turns with barge-in, wake word, spoken answers, daily briefing on start

## ✅ Phase G — SaaS
- Accounts (invite sign-up, sessions, API tokens), domains shared as viewer / editor / owner, every service checks
  every request, Heads limited to their domain, the operator's machine kept from other tenants

## ✅ Phase H — The research lab
- ✅ Research charter: the Head interviews you, drafts the charter, and the first deep research starts when you agree;
  every research run steers by it after that
- ✅ Three roles: the Head, the Researcher and Learning (the learning pipeline, its steps shown as stations)
- ✅ Growth you can measure: an exam written from held-out authoritative sources (round-trip checked), answered from
  the graph alone after every cycle — a score over time, each core question's state, the open ones researched next
- ✅ Source tiers: papers (OpenAlex, arXiv, PubMed) > official sources > news > blogs, weighed in every fact
- ✅ A second layer: synthesis pages per core question — the consensus, the debates, the open questions, the key
  sources — rewritten as the graph changes

## ⏳ Phase I — Proof
Before more features: find out whether the graph earns its keep, and make the exam a real measurement. The work
goes top to bottom, one small step at a time. `[x]` is done (with the date); a step marked *(owner)* needs a person:
running the lab, labeling, or a decision.

### I1 · An exam hold-out that holds
- [x] Exam sources leave out pages the graph has read, and near-duplicates of them, not only the same URL (2026-11-25)
- [x] Research doesn't read near-duplicates of exam sources either (a reprint found after the exam was set) (2026-11-26)
- [x] Research's "already read" check fails closed when the KG can't be reached (2026-11-27)

### I2 · Baselines on the same exam
- [x] Exam answerers are pluggable; the graph is one of them (2026-11-28)
- [x] Closed book: the model alone (2026-11-29)
- [x] Plain RAG over the stored pages, with the same token budget as the graph's context (2026-12-01)
- [x] Live search at question time, without the graph (2026-12-02)
- [x] One-shot deep research reports on the same topic (2026-12-05)
  - [x] Research writes one-shot reports on the domain, ingesting nothing and reading no exam source nor a copy of one (2026-12-03)
  - [x] The reports sit the exam: the passages of the domain's latest reports, written after the set, closest to each question (2026-12-05)
- [x] One command runs every answerer on a sitting and writes the comparison (2026-12-06)
- [ ] *(owner)* Run it on a real domain; the results go under Measured

### I3 · A progress check
- [x] Warn when a domain has had no new page or exam for a set time, not only when a service is down (2026-12-07)
- [x] Shown in the app and the briefing (2026-12-08)

### I4 · A fact audit
- [x] A stratified sample of stored facts (relation type, weight band, superseded, forgotten), exported (2026-12-09)
- [x] A labeling view in the app: correct / wrong / unsure, with the source page beside the fact (2026-12-11)
  - [x] Labels kept on the audit's facts, with a note, who and when; the pages they rest on readable whole (2026-12-10)
  - [x] The view in the app: one fact at a time, its pages beside it, correct / wrong / unsure and a note (2026-12-11)
- [x] Precision per band from the labels, with a range, in the API and the app (2026-12-12)
- [ ] *(owner)* Label about 200 facts

### I5 · The exam as a measurement
- [x] A frozen, dated test pool that never steers research, kept apart from the questions that do (2026-12-15)
  - [x] The Head reads the exam's score, never its questions or reference answers; its questions to research are the practice set's (2026-12-13)
  - [x] Every version of the exam is kept as it was set, with its date, when a new one replaces it (2026-12-14)
  - [x] A replaced version's sources stay held out, so it can be sat again later (2026-12-15)
- [x] The grader can be another model family (env), recorded with each sitting (2026-12-16)
- [ ] More questions, repeated sittings, scores with confidence intervals
  - [x] Every score with a 95 % range, questions from one page counted as fewer; the graph's lead over each baseline
    with a range, paired on the same questions (2026-12-17)
  - [ ] Repeated sittings: the same graph sat again with answers and grades written anew, the spread between them
    reported (the grading noise floor)
    - [x] The graph sits the exam N times anew, kept out of its scores; the spread and what moved each question, in
      the API and `./sovereign resit` (2026-12-18)
    - [x] Shown in the app beside the score, and a change between sittings read against it (2026-12-19)
    - [ ] *(owner)* Run it on a real domain; the spread goes under Measured
  - [x] More questions per core question, within the time a sitting may take: `EXAM_PAGES` / `EXAM_PRACTICE_PAGES`
    (1-6 pages per core question, three questions a page; defaults unchanged at 3 and 2) for the next set, cut to what
    fits `EXAM_SITTING_MINUTES` at the pace this domain's sittings were measured at (2026-12-20)
  - [ ] *(owner)* Raise `EXAM_PAGES` on a real domain once a sitting has measured its pace, and set new questions
- [x] Questions carry dates; false-premise and unanswerable questions (2026-12-29)
  - [x] Each question carries when it was written and, for a paper, the year its source was published; shown beside
    the source in the app (2026-12-21)
  - [x] The date a reference answer holds as of, read from the source where it says one, and how fast the answer
    changes (never / slowly / fast); scores per group (2026-12-23)
  - [x] Unanswerable questions: ones no public source answers, where the right answer is to say so; graded on that,
    scored apart (2026-12-24)
    - [x] Written with each set where a source itself says something isn't known, sat and counted apart from the score,
      in the API and the briefing (2026-12-23)
    - [x] Shown in the app beside the score, each with its source's words, and in the comparison with the baselines
      (2026-12-24)
  - [x] False-premise questions: written from a source against a premise it refutes, where the right answer corrects
    the premise; graded on that, scored apart (2026-12-29)
    - [x] Written with each set where a source refutes a plausible claim, sat and counted apart from the score, in the
      API and the briefing (2026-12-29)
    - [x] Shown in the app beside the score, each with its premise and its source's words, and in the comparison with
      the baselines (2026-12-29)
- [ ] Past graph snapshots re-sit the same pool: a learning curve
  - [x] The graph as it stood at a past date, rebuilt from the dates its facts, entities and pages keep, and searched
    the way Graph RAG searches today's (2026-12-30)
  - [x] The graph as it stood at several past dates sits the current set, answers and grades written anew, kept out of
    its scores; the curve in the API and `./sovereign curve` (2026-12-31)
  - [ ] Shown in the app beside the score
  - [ ] *(owner)* Run it on a real domain; the curve goes under Measured
- [ ] *(owner)* Grade a sample of answers by hand

### I6 · The Head as people meet it
- [ ] Record per answer whether the Head read the graph before answering
- [ ] Check a sample of answers: does each cited fact support its claim

### I7 · Confidence that knows copies
- [ ] Group near-duplicate pages; count each group, and each site, once
- [ ] Damp the evidence of many weak sources
- [ ] Calibrate weights on the I4 labels (Platt or isotonic) and publish the reliability diagram

### I8 · When facts were true
- [ ] `valid_from` / `valid_to` on facts, read from the text where it says
- [ ] "As of date X" questions in queries and in the exam
- [ ] Supersession precision and recall on labeled pairs

### I9 · Safer forgetting
- [ ] Re-check a fact's source before forgetting it
- [ ] Archive entities instead of deleting them
- [ ] *(owner)* Measure how often forgetting removed a true fact (I4 labels)

### I10 · Steadier extraction on the local model
- [ ] Extraction recall on a fixed set, and run-to-run agreement, against cost
- [ ] Try atomic facts and a two-pass ensemble; keep only what measurably helps

### I11 · Housekeeping
- [ ] Pin the `:latest` Docker images
- [ ] Remove what is left of the removed acting layer
- [ ] Record the token cost of one night in Claude mode
- [ ] *(owner)* A read-only public demo lab with its exam curve

### I12 · A comparison in the open
- [ ] HippoRAG 2 and Graphiti on the same pages and exam, with their own settings; the configs published

### I13 · One user, one promise
- [ ] *(owner)* Choose the first user and the one-line promise; the README and the site follow
