'use client';

import { useEffect, useRef, useState } from 'react';
import { Play, RotateCcw } from 'lucide-react';
import BotReplay from './BotReplay';
import VerdictCard from './VerdictCard';
import { BOTS, formatDate } from './bots';

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'https://api.veilproof.tech';
// The site key of the one project the API explains itself to in the browser
// (PUBLIC_DEMO_PROJECT_IDS on the backend). Without it the bots still play.
const DEMO_SITE_KEY = process.env.NEXT_PUBLIC_DEMO_SITE_KEY;
// Served from here, so this page never runs a different version than it shows.
const SDK_URL = '/sdk/veilproof-1.2.0.min.js';

const NEXT_STEP = {
  likely_human: 'A site using VeilProof lets you straight in.',
  likely_bot: 'If you are a person using this normally, we got you wrong. Try once more with the mouse.',
  inconclusive: 'You are not blocked. A site would let you in, or ask for an email code if it wants to be careful.',
  unavailable: 'The check itself failed, so nobody is called a bot. Try again in a moment.',
};
const BOT_NEXT_STEP = {
  likely_human: 'This one got through.',
  likely_bot: 'A site using VeilProof turns this form down.',
  inconclusive: 'Not blocked. This is where a site should ask for an email code.',
};

let sdk;
function loadSdk() {
  sdk ??= new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = SDK_URL;
    script.onload = () => resolve(window.VeilProof.default || window.VeilProof);
    script.onerror = () => {
      sdk = undefined;
      reject(new Error('The detector could not be loaded.'));
    };
    document.head.append(script);
  });
  return sdk;
}

export default function YouVsBot() {
  const [step, setStep] = useState('idle'); // idle | loading | filling | checking | done
  const [result, setResult] = useState(null);
  const [botId, setBotId] = useState(BOTS[0]?.id);
  const [replay, setReplay] = useState(0); // 0 = not started, then a new key per replay
  const [botDone, setBotDone] = useState(false);
  const detector = useRef(null);
  const firstField = useRef(null);
  const bot = BOTS.find((b) => b.id === botId);

  useEffect(() => () => detector.current?.destroy(), []);
  useEffect(() => {
    if (step === 'filling') firstField.current?.focus({ preventScroll: true });
  }, [step]);

  function playBot(id = botId) {
    setBotId(id);
    setBotDone(false);
    setReplay((n) => n + 1);
  }

  async function start() {
    setResult(null);
    setStep('loading');
    try {
      detector.current?.destroy();
      detector.current = await loadSdk();
      detector.current.init({ apiKey: DEMO_SITE_KEY, endpoint: API_BASE_URL, disableTelemetry: true });
      setStep('filling');
      playBot();
    } catch (err) {
      setResult({ verdict: 'unavailable', error: err.message });
      setStep('done');
    }
  }

  function check(event) {
    event.preventDefault();
    setStep('checking');
    detector.current.getDecision((decision) => {
      detector.current.destroy();
      setResult(decision);
      setStep('done');
    });
  }

  return (
    <div className="mt-10 grid lg:grid-cols-2 gap-6 items-start">
      <section className="border border-hairline rounded-xl bg-surface p-5 sm:p-6" aria-labelledby="you">
        <h2 id="you" className="text-lg font-semibold">You</h2>

        {!DEMO_SITE_KEY ? (
          <p className="mt-2 text-sm text-mute">
            The live check is not switched on yet. You can still watch the recorded bots.
          </p>
        ) : step === 'idle' || step === 'loading' ? (
          <>
            <p className="mt-2 text-sm text-mute leading-relaxed">
              Nothing is measured until you press start. After that we measure how you move, click and
              type, and send those measurements with basic browser details. What you write is never
              sent, so make something up.
            </p>
            <button type="button" onClick={start} disabled={step === 'loading'} className="mt-5 inline-flex items-center gap-2 h-11 px-5 rounded-lg bg-primary text-white text-sm font-semibold hover:bg-primaryDark disabled:opacity-60">
              <Play className="w-4 h-4" /> {step === 'loading' ? 'Loading…' : 'Start'}
            </button>
          </>
        ) : step === 'done' ? (
          <div className="mt-4 space-y-4">
            <VerdictCard result={result} next={NEXT_STEP[result.verdict]} />
            <button type="button" onClick={start} className="inline-flex items-center gap-2 h-10 px-4 rounded-lg border border-hairlineStrong text-sm font-semibold hover:bg-surfaceElevated">
              <RotateCcw className="w-4 h-4" /> Try again
            </button>
          </div>
        ) : (
          <form onSubmit={check} autoComplete="off" className="mt-4 space-y-4">
            <Field label="Name" ref={firstField} />
            <Field label="Email" inputMode="email" />
            <Field label="Message" />
            <div className="flex justify-end">
              <button type="submit" disabled={step === 'checking'} className="h-11 px-8 rounded-lg bg-primary text-white text-sm font-semibold hover:bg-primaryDark disabled:opacity-60">
                {step === 'checking' ? 'Checking…' : 'Send'}
              </button>
            </div>
          </form>
        )}
      </section>

      {bot && (
        <section className="border border-hairline rounded-xl bg-surface p-5 sm:p-6" aria-labelledby="bot">
          <div className="flex items-baseline justify-between gap-4">
            <h2 id="bot" className="text-lg font-semibold whitespace-nowrap">The bot</h2>
            <span className="text-xs text-mute text-right">Recorded {formatDate(bot.date)}, {bot.browser}</span>
          </div>
          <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Choose a bot">
            {BOTS.map((b) => (
              <button
                key={b.id}
                type="button"
                aria-pressed={b.id === botId}
                onClick={() => playBot(b.id)}
                className={`h-9 px-3 rounded-lg border text-sm ${b.id === botId ? 'border-primary bg-primarySoft text-ink' : 'border-hairline text-mute hover:text-ink'}`}
              >
                {b.name}
              </button>
            ))}
          </div>
          <p className="mt-3 text-sm text-mute">{bot.detail}</p>

          <div className="mt-4 space-y-4">
            {replay === 0 ? (
              <button type="button" onClick={() => playBot()} className="inline-flex items-center gap-2 h-10 px-4 rounded-lg border border-hairlineStrong text-sm font-semibold hover:bg-surfaceElevated">
                <Play className="w-4 h-4" /> Play recording
              </button>
            ) : (
              <BotReplay key={replay} trace={bot.trace} onDone={() => setBotDone(true)} />
            )}
            {replay > 0 && botDone && (
              <VerdictCard
                result={bot.result}
                next={`${BOT_NEXT_STEP[bot.result.verdict]} Over ${bot.runs} runs: ${bot.blocked} blocked, ${bot.unsure} not sure, ${bot.missed} got through.`}
              />
            )}
          </div>
        </section>
      )}
    </div>
  );
}

function Field({ label, ref, ...input }) {
  return (
    <label className="block text-sm text-mute">
      {label}
      <input
        ref={ref}
        {...input}
        type="text"
        autoComplete="off"
        className="mt-1.5 block w-full h-11 px-3.5 rounded-lg bg-canvas border border-hairlineStrong text-ink text-base outline-none focus:border-primary"
      />
    </label>
  );
}
