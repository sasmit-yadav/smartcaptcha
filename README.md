# VeilProof

**Bot protection that never asks people to solve a puzzle.** VeilProof looks at how a visitor moves, types and scrolls, then tells your server whether to allow or block the requestt.

[Website](https://veilproof.tech) · [Live demo](https://veilproof.tech/demo) · [npm](https://www.npmjs.com/package/veilproof) · [SDK guide](sdk/README.md)

[![VeilProof home page, with the results of its latest bot test](.github/assets/home.webp)](https://veilproof.tech)

## Results

**Latest bot test, 27 December 2026**

| Bot | Blocked |
| --- | --- |
| Form filler | 10 of 10 |
| Click-and-type script | 10 of 10 |
| Human imitator | 10 of 10 |
| Stealth browser | 5 of 5 |
| Bot built to beat VeilProof | 0 of 10 |

**The behaviour model**, measured out-of-fold on 378 sessions: it catches 84.7% of bots and wrongly flags 3.1% of people (0.978 ROC-AUC). That is a small dataset, so these scores are probably optimistic.

You can run the bot test on your own machine, with no database and no account. See [the red-team guide](tools/redteam/README.md).

## Add it to a site

```html
<script src="https://cdn.jsdelivr.net/npm/veilproof@1.2.0/dist/veilproof.min.js"
        data-site-key="vp_site_..." async defer></script>

<form data-veilproof action="/signup" method="post">
  <input name="email" type="email" required>
  <button type="submit">Sign up</button>
</form>
```

Then check the token on your server, using your secret key:

```bash
curl -X POST https://api.veilproof.tech/api/siteverify \
  -H "X-API-Key: vp_secret_..." \
  -H "Content-Type: application/json" \
  -d '{"token": "<token from the browser>"}'
```

Never put the secret key in browser code. The [SDK guide](sdk/README.md) covers npm, React and every option.

## How it works

1. **The SDK measures behaviour.** It is 36.7 KB (13.4 KB compressed) with no dependencies.
2. **Each request is signed.** The session uses its own ECDSA key and single-use codes, so a captured request cannot be sent again.
3. **The API scores the session.** A calibrated Random Forest reads 59 signals, such as pointer speed, curves, pauses and typing rhythm. An Isolation Forest looks for behaviour that no person showed.
4. **Your server gets the answer.** It receives `allow` or `block`, with a verdict that says so when there was not enough to judge.

## What is in this repository

| Folder | What it holds |
| --- | --- |
| [`sdk`](sdk) | Browser SDK in TypeScript, published on npm |
| [`sdk-backend`](sdk-backend) | API in FastAPI, with PostgreSQL |
| [`website`](website) | Public website and customer dashboard in Next.js |
| [`admin-dashboard`](admin-dashboard) | Internal dashboard in Next.js |
| [`ml-train`](ml-train) | Feature code, training scripts and model versions |
| [`tools`](tools) | Bot tests and the Cloudflare Worker |

## Run it locally

You need Node.js, Python 3.12 and PostgreSQL.

```bash
# API: copy .env.example to .env and set DATABASE_URL and SECRET_KEY first
cd sdk-backend
pip install -r requirements.txt
uvicorn main:app --reload

# Website, in a second terminal
cd website
npm install
npm run dev
```

## License

The SDK is released under the [MIT license](sdk/LICENSE).
