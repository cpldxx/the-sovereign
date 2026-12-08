import { useEffect, useState } from 'react';
import { Loader2, Trash2, TriangleAlert, Users } from 'lucide-react';
import { kg, type DomainDetail, type LearningStall, type User } from '../lib/api';
import { MembersDialog } from './MembersDialog';

/** Whether the domain still learns: a warning when it read no new page, or did not sit its exam, for days — the
 * stall no service's health dot shows. Checked when the domain loads or its counts change, and every 5 minutes. */
function useStalls(domain: string, version: number): LearningStall[] {
  // Kept with the domain they were read for: another domain's warnings never show, a recheck doesn't blink.
  const [seen, setSeen] = useState<{ domain: string; stalls: LearningStall[] } | null>(null);
  useEffect(() => {
    let alive = true;
    // A failed check shows nothing: the sidebar already says when a service is down.
    const check = () => kg.learningProgress(domain)
      .then(p => { if (alive) setSeen({ domain, stalls: p.warnings }); }).catch(() => {});
    void check();
    const t = setInterval(check, 300_000);
    return () => { alive = false; clearInterval(t); };
  }, [domain, version]);
  return seen?.domain === domain ? seen.stalls : [];
}

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="text-right">
      <div className="font-mono text-sm text-ink">{value}</div>
      <div className="text-[10px] tracking-wider text-faint uppercase">{label}</div>
    </div>
  );
}

export function DomainHeader({ detail, me, version, onDelete, onLeft }: {
  detail: DomainDetail;
  me: User;
  version: number;
  onDelete: () => Promise<void>;
  onLeft: () => Promise<void>;
}) {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { stats, role } = detail;
  const stalls = useStalls(detail.domain, version);

  return (
    <header className="flex items-center gap-6 border-b border-line px-5 py-3">
      <div className="min-w-0 flex-1">
        <h1 className="flex items-center gap-2 truncate font-mono text-[15px] text-ink">
          {detail.domain}
          {role !== 'owner' && (
            <span className="rounded-full border border-line-2 px-2 py-px font-sans text-[10px] text-dim" title="Your role in this domain">{role}</span>
          )}
        </h1>
        <p className="truncate text-xs text-dim">{detail.config.description}</p>
      </div>

      {!detail.ontology_generated && (
        <span className="flex items-center gap-1.5 rounded-full border border-accent/30 bg-accent/10 px-2.5 py-1 text-[11px] text-accent">
          <Loader2 size={11} className="animate-spin" /> generating ontology
        </span>
      )}

      {stalls.length > 0 && (
        <span role="status" className="flex min-w-0 max-w-[300px] items-center gap-1.5 rounded-full border border-bad/30 bg-bad/10 px-2.5 py-1 text-[11px] text-bad"
          title={[...stalls.map(w => w.message), "The services can all be up while nothing is learned: see the Researcher's runs and Settings › Learning"].join('\n')}>
          <TriangleAlert size={11} className="shrink-0" />
          <span className="truncate">
            {stalls.length === 1 ? stalls[0].message : 'Not learning: no new pages, exam not sat'}
          </span>
        </span>
      )}

      <div className="flex gap-5 max-sm:hidden">
        <Stat label="entities" value={stats.entity_count} />
        <Stat label="facts" value={stats.fact_count} />
        <Stat label="sources" value={stats.episode_count} />
        {stats.invalid_fact_count > 0 && <Stat label="superseded" value={stats.invalid_fact_count} />}
      </div>

      <button onClick={() => setSharing(true)} className="rounded p-1.5 text-faint hover:bg-panel-2 hover:text-ink" title="Members">
        <Users size={14} />
      </button>

      {role !== 'owner' ? null : confirm ? (
        <div className="flex items-center gap-2 text-xs">
          <span className="text-dim">Delete domain and its graph?</span>
          <button
            disabled={busy}
            onClick={async () => {
              setBusy(true); setError(null);
              try { await onDelete(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); setConfirm(false); }
            }}
            className="rounded bg-bad px-2 py-1 text-black disabled:opacity-50"
          >
            Delete
          </button>
          <button onClick={() => setConfirm(false)} className="px-1 text-faint hover:text-ink">Cancel</button>
        </div>
      ) : (
        <button onClick={() => setConfirm(true)} className="rounded p-1.5 text-faint hover:bg-panel-2 hover:text-bad" title="Delete domain">
          <Trash2 size={14} />
        </button>
      )}

      {error && <span className="max-w-[220px] truncate text-[11px] text-bad" title={error}>{error}</span>}

      {sharing && (
        <MembersDialog domain={detail.domain} me={me} role={role} onClose={() => setSharing(false)}
          onLeft={async () => { setSharing(false); await onLeft(); }} />
      )}
    </header>
  );
}
