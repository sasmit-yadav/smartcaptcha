"""The whole customer journey against a real, throwaway Postgres.

Skipped unless DATABASE_URL points at a database on this machine:

    DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/veilproof_test \\
        python -m pytest tests/test_end_to_end.py

It creates accounts and sessions, so it refuses to run against anything else.
"""
import json
import os
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))

_url = urlparse(os.getenv("DATABASE_URL", ""))
if _url.hostname not in ("127.0.0.1", "localhost") or _url.path in ("", "/unused"):
    pytest.skip("needs a throwaway local Postgres in DATABASE_URL", allow_module_level=True)

os.environ.setdefault("SECRET_KEY", "test-only-secret-key-that-is-at-least-32-bytes")
os.environ["RESEND_API_KEY"] = ""
os.environ["DEMO_MODE"] = "0"
os.environ["RATE_LIMIT_DISABLED"] = "1"

import psycopg2  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from test_signed_predict_route import _key_material, _sign  # noqa: E402

CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
SITE = "https://shop.example"
BOT = {"webdriver_flag": True}


@pytest.fixture(scope="module")
def client():
    with TestClient(main.app) as c:
        yield c


class Customer:
    def __init__(self, client):
        self.client = client
        email = f"{uuid.uuid4().hex}@example.com"
        made = client.post("/admin/register", json={"email": email, "password": "Correct-Horse-42-battery"})
        assert made.status_code == 200, made.text
        self.auth = {"Authorization": f"Bearer {made.json()['access_token']}"}
        with psycopg2.connect(os.environ["DATABASE_URL"]) as db, db.cursor() as cur:
            cur.execute("UPDATE users SET email_verified_at = NOW() WHERE email = %s", (email,))
        project = client.post("/admin/projects", headers=self.auth, json={"name": "Shop", "allowed_domains": ["shop.example"]})
        self.project = project.json()["project"]["id"]
        pair = client.post("/admin/api-keys/pair", headers=self.auth, json={"project_id": self.project}).json()
        self.site_key, self.secret_key = (_plaintext(pair, kind) for kind in ("site", "secret"))

    def patch(self, **body):
        return self.client.patch(f"/admin/projects/{self.project}", headers=self.auth, json=body)

    def visit(self, body, *, ua=CHROME, origin=SITE, signed=True):
        private_key, jwk = _key_material()
        session = str(uuid.uuid4())
        headers = {"X-API-Key": self.site_key, "User-Agent": ua, "Origin": origin}
        raw = json.dumps({"sessionId": session, "user_agent": ua, "platform": "Win32", "has_touch": False, **body}).encode()
        if signed:
            self.client.post("/api/signing/register", headers=headers, json={"sessionId": session, "publicKey": jwk})
            stamp, nonce = str(int(time.time() * 1000)), uuid.uuid4().hex
            headers.update({
                "X-VeilProof-Timestamp": stamp, "X-VeilProof-Nonce": nonce,
                "X-VeilProof-Signature": _sign(private_key, session, stamp, nonce, raw),
            })
        return self.client.post("/api/predict", headers=headers, content=raw)

    def redeem(self, token):
        return self.client.post("/api/siteverify", headers={"X-API-Key": self.secret_key}, json={"token": token}).json()

    def stats(self):
        return self.client.get(f"/admin/projects/{self.project}/stats", headers=self.auth).json()["stats"]


def _plaintext(pair, kind):
    """The one string in the create-pair response that is this kind of key."""
    found = [v for v in _strings(pair) if v.startswith(f"vp_{kind}_") and len(v) > 30]
    assert found, sorted(pair)
    return max(found, key=len)


def _strings(value):
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [s for item in value for s in _strings(item)]
    return [value] if isinstance(value, str) else []


@pytest.fixture(scope="module")
def shop(client):
    return Customer(client)


def test_bot_is_blocked_and_only_the_server_learns_why(shop):
    seen = shop.visit(BOT).json()
    assert (seen["action"], seen["verdict"], seen["mode"]) == ("block", "likely_bot", "enforce")
    assert "details" not in seen and "reasons" not in seen

    told = shop.redeem(seen["verification_token"])
    assert told["success"] and told["action"] == "block" and told["would_block"]
    assert told["reasons"][0]["code"] == told["primary_signal"]
    assert told["reasons"][0]["message"]
    # A token works once.
    assert shop.redeem(seen["verification_token"])["success"] is False


def test_another_customer_cannot_redeem_or_read(client, shop):
    other = Customer(client)
    token = shop.visit(BOT).json()["verification_token"]
    assert other.redeem(token)["success"] is False
    for call in (
        client.patch(f"/admin/projects/{shop.project}", headers=other.auth, json={"mode": "monitor"}),
        client.get(f"/admin/projects/{shop.project}/stats", headers=other.auth),
    ):
        assert call.status_code in (403, 404)


def test_monitor_mode_lets_everyone_in_but_still_reports(client):
    site = Customer(client)
    assert site.patch(mode="monitor").json()["project"]["mode"] == "monitor"
    seen = site.visit(BOT).json()
    assert (seen["action"], seen["mode"], seen["verdict"]) == ("allow", "monitor", "likely_bot")
    told = site.redeem(seen["verification_token"])
    assert told["action"] == "allow" and told["would_block"] and told["primary_signal"]

    site.visit({"event_count": 0})
    stats = site.stats()
    assert (stats["checked"], stats["flagged"], stats["inconclusive"]) == (2, 1, 1)
    assert stats["top_signals"] == [
        {"code": told["primary_signal"], "count": 1, "message": told["reasons"][0]["message"]}
    ]

    # Changing the domains leaves the mode alone, and the other way round.
    assert site.patch(allowed_domains=["shop.example", "new.example"]).json()["project"]["mode"] == "monitor"
    back = site.patch(mode="enforce").json()["project"]
    assert back["mode"] == "enforce" and len(back["allowed_domains"]) == 2
    assert site.visit(BOT).json()["action"] == "block"


def test_bad_updates_are_refused(shop):
    assert shop.patch().status_code == 400
    assert shop.patch(mode="off").status_code == 422


def test_bots_that_skip_the_browser(shop):
    assert shop.visit({}, signed=False).status_code == 401
    assert shop.visit({}, origin="https://evil.example").status_code == 403
    assert shop.visit({}, ua="python-requests/2.32").json()["action"] == "block"
