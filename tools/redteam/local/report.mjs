/**
 * Counts what happened to the bots in tools/redteam/out/local_runs.jsonl.
 *
 *   node tools/redteam/local/report.mjs          print the table
 *   node tools/redteam/local/report.mjs --site   also refresh website/data/botRuns.js
 *
 * For the website, the first completed session of each bot is the one that is
 * replayed. Do not pick a nicer one: the numbers next to it cover all of them.
 */
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const path = (p) => fileURLToPath(new URL(p, import.meta.url));
const rows = readFileSync(path('../out/local_runs.jsonl'), 'utf8').trim().split('\n').map(JSON.parse);

const bots = Object.values(Object.groupBy(rows, (r) => `${r.bot}|${r.browser}`)).map((all) => {
  const done = all.filter((r) => r.result && r.result.verdict !== 'unavailable');
  const count = (verdict) => done.filter((r) => r.result.verdict === verdict).length;
  return {
    id: all[0].bot, browser: all[0].browser, first: done[0],
    runs: done.length, blocked: count('likely_bot'), unsure: count('inconclusive'), missed: count('likely_human'),
    errors: all.length - done.length,
  };
});
console.table(bots.map(({ first, ...b }) => ({ ...b, decidedBy: first?.result.details?.primary_signal })));

if (process.argv.includes('--site')) {
  const forSite = bots.filter((b) => b.first).map(({ id, browser, runs, blocked, unsure, missed, first }) => {
    const { action, verdict, risk_score, details } = first.result;
    // Keep one pointer position per 40 ms: enough to see the path.
    let last = -Infinity;
    const trace = first.trace.filter((e) => e[0] !== 'm' || (e[1] - last >= 40 && (last = e[1], true)));
    return {
      id, browser, runs, blocked, unsure, missed, date: first.at.slice(0, 10),
      result: { action, verdict, risk_score, details }, trace,
    };
  });
  mkdirSync(path('../../../website/data'), { recursive: true });
  writeFileSync(path('../../../website/data/botRuns.js'),
    '// Written by tools/redteam/local/report.mjs --site. Real sessions, do not edit by hand.\n' +
    `export const BOT_RUNS = [\n${forSite.map((b) => `  ${JSON.stringify(b)},\n`).join('')}];\n`);
  console.log('website/data/botRuns.js updated');
}
