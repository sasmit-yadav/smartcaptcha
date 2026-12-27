'use client';

import { useEffect, useMemo, useState } from 'react';

// The recording page (tools/redteam/local/page.html) has this same layout.
const FIELDS = [
  { id: 'name', label: 'Name', y: 0, text: 'Jordan Lee' },
  { id: 'email', label: 'Email', y: 78, text: 'jordan.lee@test.com' },
  { id: 'message', label: 'Message', y: 156, text: 'Hello, please call me back' },
];
const LONGEST_REPLAY_MS = 9000;

/** Plays a recorded session back: pointer path, clicks and typing. */
export default function BotReplay({ trace, onDone }) {
  const length = trace.length ? trace[trace.length - 1][1] : 0;
  const start = trace.length ? trace[0][1] : 0;
  const speed = Math.max(1, (length - start) / LONGEST_REPLAY_MS);
  const [now, setNow] = useState(start);

  useEffect(() => {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setNow(length);
      onDone?.();
      return undefined;
    }
    let frame;
    let began;
    const tick = (t) => {
      began ??= t;
      const at = Math.min(length, start + (t - began) * speed);
      setNow(at);
      if (at < length) frame = requestAnimationFrame(tick);
      else onDone?.();
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
    // The parent remounts this component (key) to replay.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const { path, clicks, typed, pointer } = useMemo(() => {
    const seen = trace.filter((e) => e[1] <= now);
    const moves = seen.filter((e) => e[0] !== 't');
    const filled = {};
    for (const [kind, , id, chars] of seen) if (kind === 't') filled[id] = chars;
    return {
      path: moves.map(([, , x, y]) => `${x},${y}`).join(' '),
      clicks: moves.filter((e) => e[0] === 'c'),
      typed: filled,
      pointer: moves[moves.length - 1],
    };
  }, [trace, now]);

  return (
    <figure>
      <svg viewBox="-24 -18 488 346" className="w-full max-h-[320px] rounded-lg bg-canvas border border-hairline" role="img" aria-label="Recording of the bot filling in the form">
        {FIELDS.map((f) => (
          <g key={f.id} fontSize="14">
            <text x="0" y={f.y + 13} fill="#98a1ad">{f.label}</text>
            <rect x="0" y={f.y + 21} width="440" height="40" rx="6" fill="#15181f" stroke="rgba(255,255,255,.12)" />
            <text x="12" y={f.y + 46} fill="#f2f3f5">{f.text.slice(0, typed[f.id] || 0)}</text>
          </g>
        ))}
        <rect x="290" y="266" width="150" height="44" rx="6" fill="#2f6bff" />
        <text x="365" y="293" textAnchor="middle" fontSize="14" fontWeight="600" fill="#fff">Send</text>
        <polyline points={path} fill="none" stroke="#f2554a" strokeWidth="2" strokeLinejoin="round" opacity=".75" />
        {clicks.map(([, t, x, y]) => <circle key={t} cx={x} cy={y} r="9" fill="none" stroke="#f2554a" strokeWidth="2" />)}
        {pointer && <circle cx={pointer[2]} cy={pointer[3]} r="4.5" fill="#f2554a" />}
      </svg>
      <figcaption className="mt-2 text-xs text-mute">
        Took {((length - start) / 1000).toFixed(1)} s. {speed > 1.05 ? `Shown at ${speed.toFixed(1)}× speed.` : 'Shown at real speed.'}
      </figcaption>
    </figure>
  );
}
