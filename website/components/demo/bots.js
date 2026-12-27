import { BOT_RUNS } from '../../data/botRuns';

// What each recorded bot is, in words. The numbers come from the recordings.
const ABOUT = {
  fill: { name: 'Form filler', detail: 'Drops whole texts into the fields, without typing.' },
  clicktype: { name: 'Click-and-type script', detail: 'Clicks each field and types at machine speed.' },
  imitator: { name: 'Human imitator', detail: 'Curved mouse paths, pauses, uneven typing.' },
  camoufox: { name: 'Stealth browser', detail: 'Camoufox: a browser rebuilt to hide that it is automated.' },
  tuned: { name: 'Built to beat us', detail: 'An imitator we tuned against our own checks, knowing how they work.' },
};

export const BOTS = Object.keys(ABOUT).flatMap((id) => {
  const run = BOT_RUNS.find((r) => r.id === id);
  return run ? [{ ...run, ...ABOUT[id] }] : [];
});

export const formatDate = (iso) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
