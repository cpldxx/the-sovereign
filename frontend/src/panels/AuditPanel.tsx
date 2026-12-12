import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { BarChart3, ChevronLeft, ChevronRight, Download, ExternalLink, Loader2, Shuffle } from 'lucide-react';
import { kg, type AuditItem, type AuditLabel, type AuditPrecision, type AuditScore, type EpisodePage, type FactAudit } from '../lib/api';
import { TierChip } from '../components/TierChip';

const LABELS: [AuditLabel, string, string, string][] = [
  ['correct', 'Correct', 'The pages state this fact (key 1)', 'border-good/50 text-good bg-good/10'],
  ['wrong', 'Wrong', 'The pages do not state it, or state otherwise (key 2)', 'border-bad/50 text-bad bg-bad/10'],
  ['unsure', 'Unsure', 'The pages leave it open (key 3)', 'border-line-2 text-ink bg-panel-2'],
];

const when = (iso: string) => new Date(iso).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
const host = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, ''); } catch { return url.slice(0, 40); } };
const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** The page's text with the fact's two entity names marked, so the passage it rests on is quick to find. */
function marked(text: string, names: string[]): ReactNode[] {
  const terms = [...new Set(names.map(n => (n ?? '').trim()).filter(n => n.length >= 2))].sort((a, b) => b.length - a.length);
  if (!terms.length) return [text];
  // As words, as the KG's mention gate reads them: "AI" is not marked inside "said".
  return text.split(new RegExp(`(?<![\\p{L}\\p{N}])(${terms.map(escape).join('|')})(?![\\p{L}\\p{N}])`, 'giu'))
    .map((part, i) => i % 2 ? <mark key={i} className="rounded-sm bg-accent/25 px-0.5 text-ink">{part}</mark> : part);
}

/** One page a fact rests on, whole, as the graph read it; "next mention" steps through the marked names. */
function PageText({ domain, uid, names, cache }: { domain: string; uid: string; names: string[]; cache: Map<string, EpisodePage> }) {
  const [page, setPage] = useState<EpisodePage | null>(cache.get(uid) ?? null);
  const [error, setError] = useState<string | null>(null);
  const [at, setAt] = useState(-1);
  const [count, setCount] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const key = names.join('\n');
  const body = useMemo(() => (page ? marked(page.content, key.split('\n')) : null), [page, key]);   // not on every keystroke of the note

  useEffect(() => {
    let live = true;
    setError(null); setAt(-1);
    const known = cache.get(uid);
    if (known) { setPage(known); return; }
    setPage(null);
    kg.episodePage(domain, uid)
      .then(p => { cache.set(uid, p); if (live) setPage(p); })
      .catch(e => { if (live) setError((e as Error).message); });
    return () => { live = false; };
  }, [domain, uid, cache]);

  const marks = () => [...(box.current?.querySelectorAll('mark') ?? [])] as HTMLElement[];
  function go(i: number) {
    const m = marks();
    if (!m.length || !box.current) return;
    const k = ((i % m.length) + m.length) % m.length;
    box.current.scrollTop = m[k].offsetTop - box.current.clientHeight / 3;
    setAt(k);
  }
  useEffect(() => {
    if (box.current) box.current.scrollTop = 0;
    setCount(marks().length);
    go(0);
  }, [page]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (error) return <p className="p-3 text-xs text-bad">{error}</p>;
  if (!page) return <p className="flex items-center gap-1.5 p-3 text-xs text-faint"><Loader2 size={12} className="animate-spin" /> Loading the page…</p>;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-2 px-3 py-1.5 text-[10.5px] text-faint">
        <TierChip tier={page.tier} />
        {page.content_status === 'partial' && <span title="Only part of the page could be read">partial page</span>}
        <span>{page.content.length.toLocaleString()} characters</span>
        {count > 0 && (
          <button onClick={() => go(at + 1)} className="ml-auto rounded border border-line-2 px-1.5 py-0.5 text-dim hover:text-ink">
            next mention {at + 1}/{count}
          </button>
        )}
        {/^https?:\/\//.test(page.source) && (
          <a href={page.source} target="_blank" rel="noreferrer noopener" className={`${count > 0 ? '' : 'ml-auto '}flex items-center gap-1 hover:text-ink`}>
            open <ExternalLink size={10} />
          </a>
        )}
      </div>
      <div ref={box} className="relative min-h-0 flex-1 overflow-y-auto whitespace-pre-wrap break-words border-t border-line px-3 py-2 text-[11.5px] leading-relaxed text-dim">
        {body}
      </div>
    </div>
  );
}

/** Whole percents, but never "100%" or "0%" for a share that only rounds to it. */
const pct = (x: number) => ((x > 0.99 && x < 1) || (x > 0 && x < 0.01) ? `${(Math.floor(x * 1000) / 10).toFixed(1)}%` : `${Math.round(x * 100)}%`);

function ScoreRow({ name, score }: { name: string; score: AuditScore }) {
  const decided = score.correct + score.wrong;
  return (
    <tr className="border-t border-line">
      <td className="py-1 pr-3 text-dim">{name}</td>
      <td className="py-1 pr-3 text-right">{score.facts.toLocaleString()}</td>
      <td className="py-1 pr-3 text-right" title={`${score.correct} correct · ${score.wrong} wrong · ${score.unsure} unsure`}>{decided}</td>
      <td className="py-1 text-right text-ink">
        {score.precision === null || score.low === null || score.high === null ? '—' : (
          <span title={score.covered < 1 ? `Speaks for ${pct(score.covered)} of these facts: the rest sit in strata without a decided label` : undefined}>
            {pct(score.precision)} <span className="text-faint">({pct(score.low)}–{pct(score.high)})</span>{score.covered < 1 && '*'}
          </span>
        )}
      </td>
    </tr>
  );
}

/** What the labels so far say (kg/core/audit.py `precision`): the valid facts' precision per weight band, and per status. */
function Results({ result }: { result: AuditPrecision }) {
  return (
    <div className="space-y-1">
      <table className="w-full font-mono text-[10.5px]">
        <thead>
          <tr className="text-left text-faint">
            <th className="pr-3 font-normal">weight band</th>
            <th className="pr-3 text-right font-normal">facts</th>
            <th className="pr-3 text-right font-normal" title="Labels that decide: correct or wrong">labels</th>
            <th className="text-right font-normal" title="Correct over correct + wrong, each stratum weighing the facts it holds; 95% range">precision</th>
          </tr>
        </thead>
        <tbody>
          {result.bands.map(b => <ScoreRow key={b.band} name={b.band.replace('-', '–')} score={b} />)}
          <ScoreRow name="all valid facts" score={result.overall} />
          {result.statuses.filter(s => s.status !== 'valid').map(s => <ScoreRow key={s.status} name={s.status} score={s} />)}
        </tbody>
      </table>
      <p className="text-[10px]">Ranges are approximate and wide while few facts are labeled. * some strata have no decided label yet.</p>
    </div>
  );
}

/** The fact audit (kg/core/audit.py): a stratified sample of the stored facts, one at a time beside the pages it rests
 * on, labeled correct, wrong or unsure with a note. The labels give each band's precision. */
export function AuditPanel({ domain, editable }: { domain: string; editable: boolean }) {
  const [audit, setAudit] = useState<FactAudit | null | undefined>(undefined);
  const [index, setIndex] = useState(0);
  const [source, setSource] = useState(0);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState<'draw' | 'label' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AuditPrecision | null>(null);   // shown on request: it tells how the bands score
  const asked = useRef(0);   // precision requests; a label or a new sample makes an answer still on its way stale
  const pages = useRef(new Map<string, EpisodePage>()).current;
  const drafts = useRef(new Map<string, string>()).current;   // notes typed but not saved yet, per fact

  const open = useCallback((a: FactAudit | null) => {
    // The KG keeps the facts by stratum; shown in that order, a fact's place would give its status and band away.
    // Uids are random: ordered by them, the facts come mixed, and in the same order every time.
    const mixed = a && { ...a, items: [...a.items].sort((x, y) => x.uid.localeCompare(y.uid)) };
    drafts.clear();
    asked.current++;
    setResult(null);
    setAudit(mixed);
    const first = mixed?.items.findIndex(i => !i.label) ?? -1;
    setIndex(first < 0 ? 0 : first);   // resume where the labeling stopped
  }, [drafts]);

  const load = useCallback(() => {
    setError(null);
    kg.audit(domain).then(open).catch(e => setError((e as Error).message));
  }, [domain, open]);
  useEffect(load, [load]);

  const items = audit?.items ?? [];
  const item: AuditItem | undefined = items[index];
  useEffect(() => { setNote(drafts.get(item?.uid ?? '') ?? item?.note ?? ''); setSource(0); }, [audit?.uid, item?.uid]);   // eslint-disable-line react-hooks/exhaustive-deps

  function edit(text: string) {
    setNote(text);
    if (item) drafts.set(item.uid, text);
  }

  async function draw() {
    if (audit && !confirm('Draw a new sample of the stored facts? This one stays kept with its labels (in its CSV), but this view moves to the new one.')) return;
    setBusy('draw'); setError(null);
    try {
      open(await kg.drawAudit(domain));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function results() {
    if (result) { setResult(null); return; }
    const mine = ++asked.current;
    setError(null);
    try {
      const found = await kg.auditPrecision(domain);
      if (mine !== asked.current) return;
      // The KG scores the latest sample: someone may have drawn a new one since this one was loaded.
      if (found && found.audit !== audit?.uid) setError('A newer sample has been drawn since. Reload to label and score that one.');
      else setResult(found);
    } catch (e) {
      if (mine === asked.current) setError((e as Error).message);
    }
  }

  async function label(value: AuditLabel | null) {
    if (!audit || !item || busy) return;
    setBusy('label'); setError(null);
    try {
      const kept = await kg.labelAuditFact(domain, audit.uid, item.uid, value, value ? note : '');
      if (value) drafts.delete(kept.uid);
      const next = items.map(i => (i.uid === kept.uid ? kept : i));
      setAudit({ ...audit, items: next });
      asked.current++;
      setResult(null);   // the table is of the labels before this one
      if (value) {   // on to the next fact without a label, if any is left — unless you moved on meanwhile
        const after = [...next.slice(index + 1), ...next.slice(0, index)].findIndex(i => !i.label);
        if (after >= 0) setIndex(now => (now === index ? (index + 1 + after) % next.length : now));
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  function keys(e: KeyboardEvent<HTMLDivElement>) {
    const t = e.target as HTMLElement;
    if (!items.length || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey || t.closest('textarea, input')) return;
    if (e.key === 'ArrowLeft') setIndex(i => Math.max(0, i - 1));
    else if (e.key === 'ArrowRight') setIndex(i => Math.min(items.length - 1, i + 1));
    else if (editable && ['1', '2', '3'].includes(e.key)) void label(LABELS[Number(e.key) - 1][0]);
    else return;
    e.preventDefault();
  }

  if (audit === undefined) {
    return error ? (
      <div className="space-y-2 p-4 text-xs">
        <p className="text-bad">Couldn't load the audit: {error}</p>
        <button onClick={load} className="rounded-md border border-line-2 px-2.5 py-1 text-dim hover:text-ink">Try again</button>
      </div>
    ) : <div className="p-4 text-xs text-faint">Loading…</div>;
  }
  const done = items.filter(i => i.label);
  const tally = LABELS.map(([v]) => [v, done.filter(i => i.label === v).length] as const).filter(([, n]) => n);
  const dirty = !!item && note.trim() !== (item.note ?? '').trim();

  return (
    <div className="flex h-full flex-col outline-none" tabIndex={-1} onKeyDown={keys}>
      <div className="space-y-2 border-b border-line px-4 py-2.5 text-[11px] leading-snug text-faint">
        <p>
          Is what the graph holds right? Read each sampled fact against the pages it rests on and label it.
          {audit && <span className="text-dim"> {done.length} of {items.length} labeled{tally.length > 0 && ` (${tally.map(([v, n]) => `${n} ${v}`).join(' · ')})`}.</span>}
        </p>
        <div className="flex items-center gap-3">
          {editable && (
            <button onClick={() => void draw()} disabled={!!busy}
              className="flex items-center gap-1.5 rounded-md border border-line-2 px-2.5 py-1 text-[11px] text-dim hover:text-ink disabled:opacity-40"
              title="A sample of the stored facts, stratified by relation, weight band and status">
              {busy === 'draw' ? <Loader2 size={11} className="animate-spin" /> : <Shuffle size={11} />} {audit ? 'Draw a new sample' : 'Draw a sample'}
            </button>
          )}
          {audit && (
            <a href={kg.auditCsvUrl(domain)} className="flex items-center gap-1 text-dim hover:text-ink">
              <Download size={11} /> CSV
            </a>
          )}
          {audit && done.length > 0 && (
            <button onClick={() => void results()} aria-expanded={!!result} className="flex items-center gap-1 text-dim hover:text-ink"
              title="Precision per weight band, from the labels so far">
              <BarChart3 size={11} /> {result ? 'Hide precision' : 'Precision'}
            </button>
          )}
          {audit && <span className="ml-auto font-mono text-[10px]">drawn {when(audit.created_at)} · {audit.population} facts</span>}
        </div>
        {error && <p className="text-bad">{error}</p>}
        {result && <Results result={result} />}
      </div>

      {!audit || !item ? (
        <p className="mt-8 px-6 text-center text-xs text-faint">
          {audit ? 'This sample holds no facts.' : editable ? 'No audit yet. Draw a sample of the stored facts to start labeling.' : 'No audit yet.'}
        </p>
      ) : (
        <>
          <div className="space-y-2 border-b border-line px-4 py-3">
            <div className="flex items-center gap-2 font-mono text-[10px] text-faint">
              <span title="Its weight, band and status stay hidden here so they don't sway the label; the CSV has them">
                labeled blind
              </span>
              <span className="ml-auto flex items-center gap-1">
                <button onClick={() => setIndex(i => Math.max(0, i - 1))} disabled={index === 0} className="hover:text-ink disabled:opacity-30" aria-label="Previous fact"><ChevronLeft size={13} /></button>
                {index + 1} / {items.length}
                <button onClick={() => setIndex(i => Math.min(items.length - 1, i + 1))} disabled={index === items.length - 1} className="hover:text-ink disabled:opacity-30" aria-label="Next fact"><ChevronRight size={13} /></button>
              </span>
            </div>
            <p className="text-[13px] leading-snug text-ink">{item.fact}</p>
            <p className="font-mono text-[10.5px] text-faint">{item.source_name} —{item.relation}→ {item.target_name}</p>
            {editable ? (
              <>
                <textarea value={note} onChange={e => edit(e.target.value)} rows={2} maxLength={1000}
                  placeholder="Note (optional): what the page says instead, why unsure…"
                  className="w-full resize-none rounded-md border border-line bg-panel-2/50 px-2 py-1.5 text-[11.5px] text-ink placeholder:text-faint focus:border-line-2 focus:outline-none" />
                <div className="flex items-center gap-2">
                  {LABELS.map(([v, text, title, on]) => (
                    <button key={v} onClick={() => void label(v)} disabled={!!busy} title={title} aria-pressed={item.label === v}
                      className={`rounded border px-2.5 py-1 text-[11px] disabled:opacity-40 ${item.label === v ? on : 'border-line-2 text-dim hover:text-ink'}`}>
                      {text}
                    </button>
                  ))}
                  {busy === 'label' && <Loader2 size={12} className="animate-spin text-faint" />}
                  {item.label && !busy && (
                    <button onClick={() => void label(null)} className="text-[10.5px] text-faint hover:text-dim">clear</button>
                  )}
                  <span className="ml-auto text-[10px] text-faint">
                    {dirty ? 'note not saved: pick a label' : item.labeled_at ? `labeled ${when(item.labeled_at)}` : ''}
                  </span>
                </div>
              </>
            ) : (
              <p className="text-[11.5px] text-dim">
                {item.label ? <>Labeled <b className="text-ink">{item.label}</b>{item.note && <> — {item.note}</>}</> : 'Not labeled yet.'}
              </p>
            )}
          </div>

          {item.sources.length === 0 ? (
            <p className="p-4 text-xs text-faint">No page of this fact is kept any more.</p>
          ) : (
            <div className="flex min-h-0 flex-1 flex-col">
              {item.sources.length > 1 && (
                <div className="flex gap-1 overflow-x-auto px-3 pt-2">
                  {item.sources.map((s, i) => (
                    <button key={s.uid} onClick={() => setSource(i)} title={s.title || s.source}
                      className={`shrink-0 rounded-md px-2 py-0.5 text-[10.5px] ${i === source ? 'bg-panel-2 text-ink' : 'text-faint hover:text-dim'}`}>
                      {host(s.source)}
                    </button>
                  ))}
                </div>
              )}
              <p className="truncate px-3 pt-2 text-[11.5px] text-ink" title={item.sources[source]?.source}>
                {item.sources[source]?.title || host(item.sources[source]?.source ?? '')}
              </p>
              {item.sources[source] && (
                <PageText key={`${item.uid}:${item.sources[source].uid}`} domain={domain} uid={item.sources[source].uid}
                  names={[item.source_name, item.target_name]} cache={pages} />
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
