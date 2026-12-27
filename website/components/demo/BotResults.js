import { BOTS, formatDate } from './bots';

/** Every run counts here, including the ones that got through. */
export default function BotResults() {
  if (!BOTS.length) return null;
  const caught = BOTS.reduce((sum, b) => sum + b.blocked, 0);
  const total = BOTS.reduce((sum, b) => sum + b.runs, 0);

  return (
    <section className="mt-16" id="results">
      <h2 className="text-2xl font-bold tracking-tight">What we caught, and what we did not</h2>
      <p className="mt-3 max-w-2xl text-mute leading-relaxed">
        We ran each bot against this version of VeilProof in a real browser on {formatDate(BOTS[0].date)}.
        It blocked {caught} of {total} sessions. These are our own tests, not an independent benchmark.
      </p>

      <div className="mt-6 overflow-x-auto border border-hairline rounded-xl">
        <table className="w-full min-w-[560px] text-sm text-left">
          <thead className="bg-surfaceSoft text-mute">
            <tr>
              <th className="px-4 py-3 font-medium">Bot</th>
              <th className="px-4 py-3 font-medium">Browser</th>
              <th className="px-4 py-3 font-medium text-right">Blocked</th>
              <th className="px-4 py-3 font-medium text-right">Not sure</th>
              <th className="px-4 py-3 font-medium text-right">Got through</th>
            </tr>
          </thead>
          <tbody>
            {BOTS.map((b) => (
              <tr key={b.id} className="border-t border-hairline align-top">
                <td className="px-4 py-3">
                  <span className="font-medium">{b.name}</span>
                  <span className="block text-mute">{b.detail}</span>
                </td>
                <td className="px-4 py-3 text-mute whitespace-nowrap">{b.browser}</td>
                <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{b.blocked} of {b.runs}</td>
                <td className={`px-4 py-3 text-right tabular-nums ${b.unsure ? 'text-warning' : 'text-mute'}`}>{b.unsure}</td>
                <td className={`px-4 py-3 text-right tabular-nums ${b.missed ? 'text-danger' : 'text-mute'}`}>{b.missed}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="mt-6 grid md:grid-cols-2 gap-x-10 gap-y-4 max-w-4xl text-sm text-mute leading-relaxed">
        <p>
          <strong className="text-ink">Why “not sure” exists.</strong> Blocking a customer costs more
          than letting one bot reach your next check. When the evidence is thin, VeilProof says so and
          your server decides, for example by asking for an email code.
        </p>
        <p>
          <strong className="text-ink">What never blocks someone alone.</strong> A shared office Wi-Fi,
          a VPN, a busy hour on your site, unusual mouse movement, a phone or a keyboard instead of a
          mouse.
        </p>
      </div>
    </section>
  );
}
