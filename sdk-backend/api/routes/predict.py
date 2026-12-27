"""
VeilProof API — Prediction route.
POST /api/predict — takes behavioral features + fingerprint from the SDK and
returns a bot-detection decision. Requires a valid customer API key.
"""

import os
import json
import time
import uuid
import logging
from urllib.parse import urlparse

from fastapi import APIRouter, Request, HTTPException, Header, BackgroundTasks, Depends
from pydantic import BaseModel, Field

from models.inference import BotDetector
from api_key_manager import APIKeyManager
from core.verification_token import issue_token
from core.rate_limit import rate_limit, enforce
from core import request_signing

router = APIRouter()
logger = logging.getLogger("uvicorn.error")


def _check_allowed_domain(origin: str, allowed_domains) -> bool:
    """
    Check a request Origin against a project's allowed_domains list.
    Empty list = no browser origins allowed (must configure domains).
    '*' = allow any origin. Missing Origin (server-side) is not blocked.
    """
    if not origin:
        return True
    if not allowed_domains:
        return False
    if "*" in allowed_domains:
        return True

    host = urlparse(origin).hostname or origin
    host = host.lower()
    return any(host == d.lower() or host.endswith(f".{d.lower()}") for d in allowed_domains)

# Demo mode for testing (set DEMO_MODE=1 to use simple keys)
DEMO_MODE = os.getenv("DEMO_MODE", "0") == "1"
DEMO_API_KEYS = ["demo-key", "sc_live_xxxxxxxxxxxxx"]

# Projects behind the public "You vs Bot" demo. For these only, the browser is
# told why it was judged the way it was, and nothing is written to the database.
# Everyone else gets the reasons from /api/siteverify, on their own server,
# because explaining a verdict to the browser also explains it to the bot.
PUBLIC_DEMO_PROJECT_IDS = {
    p.strip() for p in os.getenv("PUBLIC_DEMO_PROJECT_IDS", "").split(",") if p.strip()
}
if DEMO_MODE:
    PUBLIC_DEMO_PROJECT_IDS.add("demo-project")

# Per-site-key ceilings (per minute). A site key is shared by every visitor of
# a site, so this has to fit a busy minute, not one person.
SIGNING_REGISTER_KEY_LIMIT = int(os.getenv("SIGNING_REGISTER_KEY_LIMIT", "600"))
PREDICT_KEY_LIMIT = int(os.getenv("PREDICT_KEY_LIMIT", "600"))

_detector = None


def get_detector() -> BotDetector:
    """Lazily create the model singleton (warmed at startup from main.py)."""
    global _detector
    if _detector is None:
        _detector = BotDetector()
    return _detector


def verify_key_or_demo(api_key: str):
    """Verify an API key, honouring DEMO_MODE. Returns key info or None."""
    if DEMO_MODE and api_key in DEMO_API_KEYS:
        return {
            'key_id': 'demo',
            'project_id': 'demo-project',
            'project_name': 'Demo Project',
            'owner_id': 'demo-user',
            'owner_email': 'demo@example.com',
            'company_name': 'Demo Company',
            'is_admin': False,
            'allowed_domains': ['*']
        }
    return APIKeyManager.verify_api_key(api_key)


class SigningKeyRegistration(BaseModel):
    sessionId: str = Field(..., min_length=1, max_length=100)
    publicKey: dict


@router.post(
    "/api/signing/register",
    dependencies=[Depends(rate_limit("signing_register_ip", limit=300, window_seconds=60))],
)
async def register_signing_key(
    payload: SigningKeyRegistration,
    authorization: str = Header(None),
    x_api_key: str = Header(None, alias="X-API-Key"),
    origin: str = Header(None, alias="Origin"),
):
    """Register the browser-generated public key for one SDK session."""
    api_key = x_api_key
    if not api_key and authorization and authorization.startswith("Bearer "):
        api_key = authorization[7:]
    if not api_key:
        raise HTTPException(status_code=401, detail="Missing API key")

    key_info = verify_key_or_demo(api_key)
    if not key_info:
        raise HTTPException(status_code=403, detail="Invalid or inactive API key")
    if key_info.get("key_type") == "secret":
        raise HTTPException(status_code=403, detail="Secret keys cannot register browser signing keys")
    if not _check_allowed_domain(origin, key_info.get("allowed_domains")):
        raise HTTPException(status_code=403, detail="Origin not allowed for this API key")

    enforce("signing_register_key", key_info["key_id"], limit=SIGNING_REGISTER_KEY_LIMIT, window_seconds=60)
    if request_signing.REQUEST_SIGNING_DISABLED:
        return {"registered": False, "enabled": False}

    try:
        expires_at = request_signing.register_session_key(
            key_info["project_id"],
            payload.sessionId,
            payload.publicKey,
        )
    except request_signing.RegistrationError as exc:
        request_signing.record_register_outcome(ok=False, conflict=True)
        logger.info(
            "signing_register conflict project=%s reason=%s",
            key_info["project_id"],
            str(exc),
        )
        raise HTTPException(status_code=409, detail=str(exc))
    request_signing.record_register_outcome(ok=True)
    return {
        "registered": True,
        "enabled": True,
        "expiresAt": expires_at,
        # Lets the SDK sign with our time when the visitor's clock is wrong.
        "serverTime": int(time.time() * 1000),
    }


@router.post("/api/predict", dependencies=[Depends(rate_limit("predict_ip", limit=300, window_seconds=60))])
async def predict(
    request: Request,
    background_tasks: BackgroundTasks,
    authorization: str = Header(None),
    x_api_key: str = Header(None, alias="X-API-Key"),
    origin: str = Header(None, alias="Origin"),
    x_signature: str = Header(None, alias="X-VeilProof-Signature"),
    x_nonce: str = Header(None, alias="X-VeilProof-Nonce"),
    x_timestamp: str = Header(None, alias="X-VeilProof-Timestamp"),
):
    """
    Prediction API for SDK customers
    Takes behavioral features and returns bot detection decision
    """
    # Never log full credential headers — key prefix only
    logger.debug("Auth headers present: authorization=%s, x_api_key=%s", bool(authorization), bool(x_api_key))

    # Extract API key from X-API-Key header (SDK sends it this way)
    api_key = x_api_key

    # Fallback to Authorization header
    if not api_key and authorization and authorization.startswith("Bearer "):
        api_key = authorization[7:]

    logger.debug("Extracted API key: %s...", api_key[:12] if api_key else None)

    # Verify API key
    if not api_key:
        raise HTTPException(status_code=401, detail="Missing API key")

    key_info = verify_key_or_demo(api_key)
    if not key_info:
        logger.debug("API key verification failed for: %s...", api_key[:12])
        raise HTTPException(status_code=403, detail="Invalid or inactive API key")

    # Secret keys are for server-side /api/siteverify calls only — never
    # accepted here, where a leaked-in-the-browser key would be catastrophic.
    if key_info.get('key_type') == 'secret':
        raise HTTPException(status_code=403, detail="Secret keys cannot be used with /api/predict — use your site key")

    enforce("predict_key", key_info['key_id'], limit=PREDICT_KEY_LIMIT, window_seconds=60)

    logger.debug("API key verified successfully for project: %s", key_info['project_name'])

    if not _check_allowed_domain(origin, key_info.get('allowed_domains')):
        logger.debug("Origin '%s' not in allowed_domains for project %s", origin, key_info['project_name'])
        raise HTTPException(status_code=403, detail="Origin not allowed for this API key")

    # Raw bytes, not a re-parsed/re-serialized body — the signature (below)
    # is computed over exactly what was sent on the wire, same as webhook
    # signature schemes (Stripe/GitHub/Slack), to avoid any cross-language
    # JSON re-serialization mismatch (e.g. `50` vs `50.0`).
    raw_body = await request.body()
    try:
        body = json.loads(raw_body)
    except ValueError:
        raise HTTPException(status_code=400, detail="Malformed JSON body")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="JSON body must be an object")

    body_session_id = body.get("sessionId")
    session_id = body_session_id or str(uuid.uuid4())

    # Request signing: session-bound ECDSA + nonce + timestamp.
    # Default mode is strict — see core/request_signing.py.
    sig_result = request_signing.verify_signature(
        project_id=key_info["project_id"],
        session_id=body_session_id,
        timestamp_header=x_timestamp,
        nonce=x_nonce,
        raw_body=raw_body,
        signature_hex=x_signature,
    )
    request_signing.record_predict_outcome(sig_result)
    if not sig_result.ok:
        logger.info(
            "signing_reject project=%s sdk=%s code=%s reason=%s",
            key_info["project_id"],
            body.get("sdkVersion"),
            sig_result.error_code,
            sig_result.reason,
        )
        raise HTTPException(
            status_code=401,
            detail={
                "error": "request_signature_failed",
                "error_code": sig_result.error_code or "signature_invalid",
                "message": sig_result.reason or "Request signature verification failed",
            },
            headers={"WWW-Authenticate": 'VeilProof-Signature realm="predict"'},
        )
    if sig_result.unsigned:
        logger.debug(
            "signing_unsigned project=%s sdk=%s mode=%s",
            key_info["project_id"],
            body.get("sdkVersion"),
            request_signing.REQUEST_SIGNING_MODE,
        )

    try:
        logger.debug("Received body keys: %s", list(body.keys()))

        # Honeypot (strategy step 7): a hidden field the customer's form marks
        # filled is a near-certain bot — decisive on its own, independent of
        # behaviour/fingerprint. Kept out of `features` (not a model input).
        honeypot_triggered = bool(body.get('honeypot_triggered', False))

        # Extract features and fingerprint data
        features = {k: v for k, v in body.items() if k not in ['webdriver_flag', 'user_agent', 'has_touch', 'platform', 'sdkVersion', 'sessionId', 'honeypot_triggered', 'automation_score', 'automation_signals']}
        fingerprint = {
            'webdriver_flag': body.get('webdriver_flag', False),
            'user_agent': body.get('user_agent', ''),
            'has_touch': body.get('has_touch', False),
            'platform': body.get('platform', ''),
            'automation_score': float(body.get('automation_score', 0) or 0),
            'automation_signals': body.get('automation_signals') or [],
        }

        # Network-layer signals (strategy step 2): IP/ASN reputation +
        # non-browser UA now, JA4 the moment an edge forwards it. Header keys
        # are lower-cased for the evaluator; the direct socket peer is the
        # fallback client IP when no proxy/edge sets X-Forwarded-For.
        from core.network_signals import evaluate_network
        from core.velocity import record_and_score
        lower_headers = {k.lower(): v for k, v in request.headers.items()}
        direct_ip = request.client.host if request.client else None
        net = evaluate_network(lower_headers, direct_ip=direct_ip)

        # Cross-session velocity (strategy step 6 / §B.5): request rate per IP
        # and subnet, counted separately for every project. Two keys are left
        # out on purpose because they count popularity, not abuse:
        #   - the ASN, unless it is a hosting provider (a busy Indian site gets
        #     most of its visitors from two or three mobile carriers);
        #   - user agent + platform, which thousands of people share.
        project_id = str(key_info['project_id'])
        vel = record_and_score(
            net.client_ip,
            user_agent=fingerprint.get('user_agent', ''),
            asn=net.asn if net.is_datacenter_ip else None,
            scope=project_id,
        )

        # Evidence no real visitor's browser produces.
        hard_signals = []
        if honeypot_triggered:
            hard_signals.append("honeypot_filled")
        if net.non_browser_ua:
            hard_signals.append("non_browser_client")
        if net.cf_bot_score is not None and net.cf_bot_score <= 1:
            hard_signals.append("edge_definite_bot")

        result = dict(get_detector().predict_session(
            features, fingerprint_data=fingerprint,
            network_score=net.network_score, velocity_score=vel.velocity_score,
            hard_signals=hard_signals,
            project_id=key_info['project_id'], session_id=session_id,
        ))
        details = result.pop('details', None) or {}

        # Monitor mode: judge every visitor, block nobody. The customer's
        # server still learns what would have happened, via /api/siteverify.
        mode = key_info.get('mode') or 'enforce'
        would_block = result.get('action') == 'block'
        label = result.get('action', 'block')
        if mode == 'monitor':
            result['action'] = 'allow'
        result['mode'] = mode

        is_public_demo = project_id in PUBLIC_DEMO_PROJECT_IDS
        if not is_public_demo:
            from core.database import insert_session_prediction
            background_tasks.add_task(
                insert_session_prediction,
                session_id=session_id,
                project_id=key_info['project_id'],
                device_type=body.get('deviceType', 'desktop' if not body.get('has_touch') else 'mobile'),
                user_agent=fingerprint.get('user_agent', ''),
                risk_score=float(result.get('risk_score', 0)),
                webdriver_flag=fingerprint.get('webdriver_flag', False),
                label=label,
                api_key_id=key_info['key_id'],
                verdict=result.get('verdict'),
                primary_signal=details.get('primary_signal'),
            )
            background_tasks.add_task(APIKeyManager.update_last_used, key_info['key_id'])

        # Issue a signed, single-use verify token so the customer's *server*
        # can confirm this decision happened via /api/siteverify — the
        # browser response alone is not a trust boundary (a bot can ignore
        # or fake it).
        result['verification_token'] = issue_token(
            project_id=key_info['project_id'],
            session_id=session_id,
            risk_score=float(result.get('risk_score', 0)),
            action=result.get('action', 'block'),
            hostname=(urlparse(origin).hostname if origin else None),
            site_key_id=key_info['key_id'],
            verdict=result.get('verdict'),
            mode=mode,
            details={**details, "would_block": would_block},
        )
        # Echo session id so red-team / customers can label & reconcile rows.
        result['session_id'] = session_id
        if is_public_demo:
            result['details'] = details

        logger.debug("Prediction result: %s", result)

        return result

    except Exception as e:
        logger.error(f"Prediction error: {e}")
        raise HTTPException(status_code=500, detail="Prediction failed")
