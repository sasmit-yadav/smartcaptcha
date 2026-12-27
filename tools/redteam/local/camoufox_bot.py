"""Camoufox (a Firefox patched to hide automation) with its human-like cursor.

    python tools/redteam/local/camoufox_bot.py [runs]

Needs serve.py running, `pip install camoufox` and `python -m camoufox fetch`.
Appends to tools/redteam/out/local_runs.jsonl like bots.mjs does.
"""
import asyncio
import datetime
import json
import random
import sys
from pathlib import Path

from camoufox.async_api import AsyncCamoufox

OUT = Path(__file__).resolve().parents[1] / "out" / "local_runs.jsonl"
TEXT = {"name": "Jordan Lee", "email": "jordan.lee@test.com", "message": "Hello, please call me back"}


async def session(browser):
    page = await browser.new_page()
    row = {
        "bot": "camoufox",
        "browser": f"Camoufox {browser.version.split('.')[0]}",
        "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    try:
        await page.goto("http://127.0.0.1:8110/")
        await page.wait_for_function("window.READY")
        for field, text in TEXT.items():
            await page.click(f"#{field}")
            for char in text:
                await page.keyboard.down(char)
                await asyncio.sleep(random.uniform(0.045, 0.12))
                await page.keyboard.up(char)
                await asyncio.sleep(random.uniform(0.04, 0.19))
        await page.click("#send")
        await page.wait_for_function("window.RESULT", timeout=20000)
        row.update(await page.evaluate("({ result: window.RESULT, trace: window.TRACE })"))
    except Exception as err:
        row["error"] = str(err).splitlines()[0]
    await page.close()
    with OUT.open("a", encoding="utf-8") as out:
        out.write(json.dumps(row) + "\n")


async def main(runs):
    OUT.parent.mkdir(exist_ok=True)
    async with AsyncCamoufox(headless=True, humanize=True) as browser:
        for _ in range(runs):  # one at a time: it stalls when pages compete
            await session(browser)


asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 3))
