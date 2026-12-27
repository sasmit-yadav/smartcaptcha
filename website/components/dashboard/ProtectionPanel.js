'use client';

import { useEffect, useState } from 'react';

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'https://api.veilproof.tech';

const MODES = [
  { id: 'monitor', name: 'Watch only', detail: 'Everyone is let in. You see who would have been blocked.' },
  { id: 'enforce', name: 'Block bots', detail: 'Sessions judged to be bots are blocked.' },
];

const api = (path, options = {}) =>
  fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${localStorage.getItem('veilproof_token')}` },
  });

/** What was decided in the last seven days, and whether bots are blocked. */
export default function ProtectionPanel({ project, onUpdated }) {
  const [stats, setStats] = useState(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const mode = project.mode || 'enforce';

  useEffect(() => {
    let current = true;
    setStats(null);
    setError('');
    api(`/admin/projects/${project.id}/stats`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.status))))
      .then((data) => { if (current) setStats(data.stats); })
      .catch(() => { if (current) setStats('failed'); });
    return () => { current = false; };
  }, [project.id]);

  async function choose(next) {
    if (next === mode || saving) return;
    setSaving(true);
    setError('');
    try {
      const response = await api(`/admin/projects/${project.id}`, { method: 'PATCH', body: JSON.stringify({ mode: next }) });
      const data = await response.json();
      if (!data.success) throw new Error();
      onUpdated(data.project);
    } catch {
      setError('The mode was not changed. Please try again.');
    }
    setSaving(false);
  }

  return (
    <div className="mb-6 card p-6">
      <h3 className="font-bold text-base mb-4">Protection</h3>

      <div className="grid sm:grid-cols-2 gap-3" role="radiogroup" aria-label="Protection mode">
        {MODES.map((m) => (
          <button
            key={m.id}
            type="button"
            role="radio"
            aria-checked={mode === m.id}
            disabled={saving}
            onClick={() => choose(m.id)}
            className={`text-left p-4 rounded-md border transition-colors disabled:opacity-60 ${mode === m.id ? 'border-primary bg-primarySoft' : 'border-hairline hover:border-hairlineStrong'}`}
          >
            <span className="flex items-center gap-2.5 font-semibold text-sm">
              <span className={`w-4 h-4 rounded-full border-2 shrink-0 ${mode === m.id ? 'border-primary bg-primary shadow-[inset_0_0_0_2px_#111318]' : 'border-stone'}`} />
              {m.name}
            </span>
            <span className="block mt-1.5 text-mute text-sm">{m.detail}</span>
          </button>
        ))}
      </div>
      {error && <p className="mt-3 text-danger text-sm" role="alert">{error}</p>}

      <h4 className="mt-6 text-sm font-semibold">Last 7 days</h4>
      {stats === null && <p className="mt-2 text-mute text-sm">Loading…</p>}
      {stats === 'failed' && <p className="mt-2 text-mute text-sm">The numbers could not be loaded.</p>}
      {stats?.checked === 0 && (
        <p className="mt-2 text-mute text-sm">No visitors checked yet. New sites are best started in “Watch only”.</p>
      )}
      {stats?.checked > 0 && (
        <>
          <dl className="mt-3 grid grid-cols-3 gap-3">
            <Stat label="Visitors checked" value={stats.checked} />
            <Stat label="Judged a bot" value={stats.flagged} total={stats.checked} />
            <Stat label="Not sure" value={stats.inconclusive} total={stats.checked} />
          </dl>
          {stats.top_signals.length > 0 && (
            <>
              <h4 className="mt-6 text-sm font-semibold">What gave the bots away</h4>
              <ul className="mt-2 divide-y divide-white/5 text-sm">
                {stats.top_signals.map((s) => (
                  <li key={s.code} className="py-2 flex justify-between gap-4">
                    <span className="text-mute">{s.message || s.code}</span>
                    <span className="tabular-nums">{s.count.toLocaleString('en-IN')}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
      <p className="mt-6 text-mute text-xs">Project ID: <code className="text-ink break-all">{project.id}</code></p>
    </div>
  );
}

function Stat({ label, value, total }) {
  return (
    <div className="p-3 rounded-md bg-canvas border border-hairline">
      <dt className="text-mute text-xs">{label}</dt>
      <dd className="mt-1 text-xl font-bold tabular-nums">
        {value.toLocaleString('en-IN')}
        {total ? <span className="ml-1.5 text-xs font-normal text-mute">{((value / total) * 100).toFixed(1)}%</span> : null}
      </dd>
    </div>
  );
}
