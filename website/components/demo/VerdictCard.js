import { CircleHelp, ShieldAlert, ShieldCheck, WifiOff } from 'lucide-react';

const VERDICTS = {
  likely_human: { label: 'Human', icon: ShieldCheck, text: 'text-success', bar: 'bg-success', box: 'border-success/30 bg-successSoft' },
  likely_bot: { label: 'Bot', icon: ShieldAlert, text: 'text-danger', bar: 'bg-danger', box: 'border-danger/30 bg-dangerSoft' },
  inconclusive: { label: 'Not sure', icon: CircleHelp, text: 'text-warning', bar: 'bg-warning', box: 'border-warning/30 bg-warningSoft' },
  unavailable: { label: 'Could not check', icon: WifiOff, text: 'text-mute', bar: 'bg-mute', box: 'border-hairlineStrong bg-surfaceSoft' },
};

const GROUPS = [
  ['behavior', 'Movement'],
  ['device', 'Browser'],
  ['traffic', 'Connection'],
];

/** One result, drawn the same way for the visitor and for the bot. */
export default function VerdictCard({ result, next }) {
  const { label, icon: Icon, text, bar, box } = VERDICTS[result.verdict] || VERDICTS.unavailable;
  const { reasons = [], scores = {} } = result.details || {};
  const checked = result.verdict !== 'unavailable';

  return (
    <div className={`border rounded-xl p-5 ${box}`} role="status">
      <div className="flex items-center justify-between gap-4">
        <span className={`flex items-center gap-2.5 text-xl font-bold ${text}`}>
          <Icon className="w-6 h-6 shrink-0" /> {label}
        </span>
        {checked && (
          <span className="text-sm text-mute">
            Risk <strong className="text-ink text-lg">{Math.round(result.risk_score)}</strong> / 100
          </span>
        )}
      </div>

      {reasons.length > 0 && (
        <ul className="mt-3 space-y-1.5 text-sm text-ink/90">
          {reasons.map((r) => <li key={r.code}>{r.message}</li>)}
        </ul>
      )}

      {checked && result.details && (
        <dl className="mt-4 grid grid-cols-3 gap-3">
          {GROUPS.map(([key, name]) => {
            const score = scores[key];
            return (
              <div key={key}>
                <dt className="text-xs text-mute">{name}</dt>
                <dd className="mt-0.5 text-sm font-semibold">
                  {score == null ? <span className="font-normal text-mute">Not judged</span> : Math.round(score)}
                </dd>
                <div className="mt-1.5 h-1 rounded-full bg-white/10 overflow-hidden" aria-hidden="true">
                  <div className={`h-full ${bar}`} style={{ width: `${score || 0}%` }} />
                </div>
              </div>
            );
          })}
        </dl>
      )}

      {next && <p className="mt-4 text-sm text-mute">{next}</p>}
    </div>
  );
}
