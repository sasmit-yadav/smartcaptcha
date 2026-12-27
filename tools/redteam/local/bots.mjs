/**
 * Real browsers driven by real automation, against serve.py on this machine.
 *
 *   node tools/redteam/local/bots.mjs [chrome|msedge] [bot,bot] [runs]
 *
 * Every session is appended to tools/redteam/out/local_runs.jsonl; read it
 * with report.mjs. Needs Playwright (npm i playwright) and the browser named.
 */
import { appendFileSync, existsSync, mkdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const { chromium } = createRequire(import.meta.url)('playwright'); // NODE_PATH works too

const OUT = fileURLToPath(new URL('../out/', import.meta.url));
const TEXT = { name: 'Jordan Lee', email: 'jordan.lee@test.com', message: 'Hello, please call me back' };
const rand = (a, b) => a + Math.random() * (b - a);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function curveTo(page, mouse, x, y) {
  const from = { ...mouse }, dx = x - from.x, dy = y - from.y;
  const a = { x: from.x + dx * rand(.2, .4) + rand(-45, 45), y: from.y + dy * rand(.1, .3) + rand(-35, 35) };
  const b = { x: from.x + dx * rand(.6, .8) + rand(-40, 40), y: from.y + dy * rand(.7, .95) + rand(-30, 30) };
  const steps = Math.max(12, Math.round(Math.hypot(dx, dy) / rand(9, 16)));
  for (let i = 1; i <= steps; i++) {
    let t = i / steps;
    t = t < .5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
    const u = 1 - t;
    const on = (p, q, r, s) => u ** 3 * p + 3 * u * u * t * q + 3 * u * t * t * r + t ** 3 * s + rand(-1, 1);
    await mouse.go(page, on(from.x, a.x, b.x, x), on(from.y, a.y, b.y, y));
    await sleep(rand(8, 20));
  }
  Object.assign(mouse, { x, y });
}

async function clickLikeAHand(page, mouse, selector) {
  const box = await page.locator(selector).boundingBox();
  await curveTo(page, mouse, box.x + box.width * rand(.3, .7), box.y + box.height * rand(.3, .7));
  await sleep(rand(60, 180));
  await page.mouse.down();
  await sleep(rand(50, 110));
  await page.mouse.up();
}

async function imitate(page, go = (p, x, y) => p.mouse.move(x, y)) {
  const mouse = { x: rand(100, 700), y: rand(100, 300), go };
  for (const [id, text] of Object.entries(TEXT)) {
    await clickLikeAHand(page, mouse, `#${id}`);
    await sleep(rand(150, 500));
    for (const char of text) {
      await page.keyboard.down(char);
      await sleep(rand(45, 120));
      await page.keyboard.up(char);
      await sleep(rand(40, 190));
    }
    await sleep(rand(150, 600));
  }
  await clickLikeAHand(page, mouse, '#send');
}

const BOTS = {
  /** Puts whole texts into the fields. */
  fill: async (page) => {
    for (const id in TEXT) await page.fill(`#${id}`, TEXT[id]);
    await page.click('#send');
  },
  /** Clicks each field and types at machine speed. */
  clicktype: async (page) => {
    for (const id in TEXT) {
      await page.click(`#${id}`);
      await page.keyboard.type(TEXT[id]);
    }
    await page.click('#send');
  },
  /** Curved mouse paths, uneven typing. */
  imitator: (page) => imitate(page),
};
const CONTEXT = {}; // extra browser-context options per bot

// Bots that are known to get past us stay out of this public repository. If
// tools/redteam/out/private_bots.mjs exists (git-ignored), it adds its own.
const privateBots = new URL('../out/private_bots.mjs', import.meta.url);
if (existsSync(privateBots)) (await import(privateBots)).default({ BOTS, CONTEXT, imitate });

const [channel = 'msedge', list = Object.keys(BOTS).join(), runs = '3'] = process.argv.slice(2);
const browser = await chromium.launch({ channel, args: ['--disable-blink-features=AutomationControlled'] });
const major = browser.version().split('.')[0];
const userAgent = `Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${major}.0.0.0 Safari/537.36${channel === 'msedge' ? ` Edg/${major}.0.0.0` : ''}`;
const label = `${channel === 'msedge' ? 'Edge' : 'Chrome'} ${major}`;
mkdirSync(OUT, { recursive: true });

async function session(bot) {
  const context = await browser.newContext({ userAgent, ...CONTEXT[bot] });
  const page = await context.newPage();
  const row = { bot, browser: label, at: new Date().toISOString() };
  try {
    await page.goto('http://127.0.0.1:8110/');
    await page.waitForFunction(() => window.READY);
    await sleep(400);
    await BOTS[bot](page);
    await page.waitForFunction(() => window.RESULT, null, { timeout: 20000 });
    Object.assign(row, await page.evaluate(() => ({ result: window.RESULT, trace: window.TRACE })));
  } catch (err) {
    row.error = err.message.split('\n')[0];
  }
  await context.close();
  appendFileSync(`${OUT}local_runs.jsonl`, JSON.stringify(row) + '\n');
}

const queue = list.split(',').flatMap((bot) => Array(Number(runs)).fill(bot));
await Promise.all(Array.from({ length: 4 }, async () => {
  while (queue.length) await session(queue.shift());
}));
await browser.close();
