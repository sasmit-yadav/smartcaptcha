"""
Decision policy: turns evidence into allow / block without punishing people
for things they do not control.

Every signal belongs to one of four groups:

  device     the browser itself (webdriver, spoofed APIs, engine mismatch)
  behaviour  how the visitor moved, clicked and typed
  traffic    where the request came from (datacenter / VPN IP, request rate)
  replay     a session almost identical to an earlier one

and has one of two strengths:

  decisive    a real person's browser does not produce this; blocks alone
  supporting  unusual, but real people produce it too (office WiFi, VPN,
              odd hardware, an unsure model); never blocks alone

A session is blocked when there is at least one decisive signal, or when
supporting signals from two *different* groups agree. IP reputation and request
rate are deliberately one group: a company VPN trips both at once, and that
is one fact, not two.

The behaviour model was trained on mouse sessions from 65 people and has never
seen a touch session, so it is only consulted when there is enough mouse
movement to judge, and it only blocks alone when it is more certain than it
ever was about any of those 65 people. Otherwise the verdict is "inconclusive"
and the customer's server decides (e.g. ask for an email code).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

BLOCK_AT = 50.0
# Highest score a session that is NOT blocked may report. Keeps the public
# contract "risk_score >= 50 <=> block" true after rounding.
MAX_ALLOWED_SCORE = 49.0

# The model blocks alone at/above this behaviour score. The most bot-like of
# the 65 training humans scored 83 (out-of-fold probability 0.867).
BEHAVIOR_ALONE_BLOCK = float(os.getenv("BEHAVIOR_ALONE_BLOCK_SCORE", "85"))
# Device evidence at/above this counts as supporting (mild mismatches).
DEVICE_SUPPORTING = 40.0
# Fewest mouse-move samples (50 ms apart) before the mouse model is consulted.
MIN_MOUSE_MOVES = int(os.getenv("BEHAVIOR_MIN_MOUSE_MOVES", "20"))
MIN_ACTIVE_SECONDS = 1.5

# What a lone supporting signal may contribute to the reported score.
_SUPPORTING_CAP = {"device": 45.0, "behaviour": 45.0, "traffic": 35.0, "replay": 40.0}
_ANOMALY_CAP = 35.0

VERDICT_HUMAN = "likely_human"
VERDICT_BOT = "likely_bot"
VERDICT_INCONCLUSIVE = "inconclusive"

EVIDENCE_SUFFICIENT = "sufficient"

# code -> (plain-language message, group)
_MESSAGES = {
    "honeypot_filled": ("A hidden form field that people cannot see was filled in.", "device"),
    "non_browser_client": ("The request came from a script, not a web browser.", "device"),
    "edge_definite_bot": ("The network edge identified this client as automated.", "device"),
    "automation_tool": ("The browser is being driven by an automation tool.", "device"),
    "headless_browser": ("The browser says it is running without a screen.", "device"),
    "input_not_from_device": ("Clicks were injected by software, not made with a mouse.", "device"),
    "browser_mismatch": ("The browser is pretending to be a different browser or system.", "device"),
    "pointer_between_pixels": ("The pointer stops between screen pixels, which a mouse on Windows does not do.", "behaviour"),
    "browser_unusual": ("Some browser details do not fit together.", "device"),
    "movement_bot_like": ("Mouse and typing patterns closely match known bots.", "behaviour"),
    "movement_suspicious": ("Mouse and typing patterns look partly automated.", "behaviour"),
    "scripted_input": ("The form was operated by software, not by hand.", "behaviour"),
    "pointer_jumps": ("The pointer reaches buttons without travelling to them.", "behaviour"),
    "instant_keys": ("Keys are released faster than fingers can.", "behaviour"),
    "fields_filled_at_once": ("Several form fields were filled within the same second, without typing.", "behaviour"),
    "form_filled_by_script": ("The form was filled in by a script, then submitted without moving the mouse.", "behaviour"),
    "network_shared_or_hosted": ("The connection comes from a hosting provider or VPN.", "traffic"),
    "traffic_burst": ("Many requests came from this network in a short time.", "traffic"),
    "replayed_session": ("This session is a copy of an earlier one.", "replay"),
    "similar_session": ("This session is very similar to an earlier one.", "replay"),
    # Information only: never part of the block decision.
    "movement_uncommon": ("The movement is unusual, which alone proves nothing.", "info"),
    "touch_not_judged": ("Touch sessions are not judged by movement.", "info"),
    "keyboard_not_judged": ("Mostly keyboard use, so there was no mouse movement to judge.", "info"),
    "too_little_activity": ("There was too little activity to judge.", "info"),
    "no_activity": ("The visitor had not done anything on the page yet.", "info"),
    "nothing_suspicious": ("Nothing pointed to automation.", "info"),
}


def signal_message(code: str) -> str:
    """Plain-language text for a signal code."""
    return _MESSAGES.get(code, (code, ""))[0]


_EVIDENCE_REASON = {
    "touch": "touch_not_judged",
    "keyboard": "keyboard_not_judged",
    "too_little": "too_little_activity",
    "none": "no_activity",
}


@dataclass
class Decision:
    action: str                    # 'allow' | 'block'
    verdict: str                   # likely_human | likely_bot | inconclusive
    risk_score: float              # 0-100, >= 50 exactly when action == 'block'
    primary_signal: str            # code of the signal that settled it
    reasons: List[Dict[str, str]] = field(default_factory=list)


def _num(features: Dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        value = features.get(key, default)
        return float(default if value is None else value)
    except (TypeError, ValueError):
        return default


def assess_evidence(features: Dict[str, Any], fingerprint: Optional[Dict[str, Any]] = None) -> str:
    """Is there enough of the right kind of activity for the mouse model?

    Returns 'sufficient', 'touch', 'keyboard', 'too_little' or 'none'.
    """
    fingerprint = fingerprint or {}
    events = _num(features, "event_count")
    keys = _num(features, "key_count")
    clicks = _num(features, "click_count")
    moves = round(_num(features, "mouse_event_ratio") * events)
    ua = str(fingerprint.get("user_agent") or "").lower()

    if events <= 0 and keys <= 0 and clicks <= 0:
        return "none"
    # Older SDKs always report 0 touch events, so a phone/tablet user agent
    # counts as touch too. Touch pointers also emit "mouse move" samples.
    phone = any(m in ua for m in ("android", "iphone", "ipad", "ipod"))
    if phone or _num(features, "touch_event_count") > 0:
        return "touch"
    if moves < MIN_MOUSE_MOVES:
        return "keyboard" if keys >= 8 else "too_little"
    if _num(features, "session_duration") < MIN_ACTIVE_SECONDS:
        return "too_little"
    return EVIDENCE_SUFFICIENT


def assess_scripted_input(features: Dict[str, Any], evidence: str) -> Dict[str, bool]:
    """Physical checks on how input arrived (SDK 1.2+; absent fields = no hit).

    `pointer_jumps`: nearly every mouse click landed far from the previous one
    with no movement in between. Eye trackers and voice control can do this,
    so it never blocks alone.
    `instant_keys`: nearly every key was released within a few ms. Text
    expanders can do this, so it never blocks alone either.
    `script_filled`: fields were set by a script and the first click came
    before the mouse had moved. A password manager plus a pointer that already
    rested on the button can do this.
    `fields_at_once`: two or more fields received whole texts, without a key
    press, inside one second. No person can do this, so it is decisive.
    `off_grid`: see checkPixelGrid in the SDK. Not yet confirmed on a wide
    range of real mice and displays, so it only ever supports.
    Phone keyboards report instant releases by design, so typing is not judged
    on touch sessions.
    """
    clicks = _num(features, "travel_click_count")
    jumps = _num(features, "travel_click_jumps")
    keys = _num(features, "key_dwell_count")
    instant = _num(features, "key_dwell_instant")
    return {
        "pointer_jumps": clicks >= 2 and jumps / clicks >= 0.8,
        "instant_keys": evidence != "touch" and keys >= 8 and instant / keys >= 0.5,
        "fields_at_once": evidence != "touch" and _num(features, "field_burst") >= 2,
        "off_grid": _num(features, "grid_moves") >= 20
        and _num(features, "grid_moves_off") / _num(features, "grid_moves") >= 0.5,
        "script_filled": _num(features, "scripted_fields") >= 2 and bool(features.get("first_click_unmoved")),
    }


def _reason(code: str, strength: str) -> Dict[str, str]:
    message, group = _MESSAGES[code]
    return {"code": code, "group": group, "strength": strength, "message": message}


def decide(
    *,
    behavior_score: float = 0.0,
    model_behavior_score: Optional[float] = None,
    evidence: str = EVIDENCE_SUFFICIENT,
    fingerprint_score: float = 0.0,
    device_code: Optional[str] = None,
    anomaly_score: float = 0.0,
    network_score: float = 0.0,
    velocity_score: float = 0.0,
    duplicate_score: float = 0.0,
    hard_signals: Iterable[str] = (),
    pointer_jumps: bool = False,
    instant_keys: bool = False,
    script_filled: bool = False,
    fields_at_once: bool = False,
    off_grid: bool = False,
    devtools_open: bool = False,
) -> Decision:
    """Apply the policy described in the module docstring.

    `devtools_open` (automation tools need it, developers use it) proves
    nothing about a visitor who types and clicks normally, but settles it for
    one whose input already looks scripted.

    `behavior_score` includes the hand-written rules; `model_behavior_score`
    is the trained model on its own and is what may block without support.
    """
    if model_behavior_score is None:
        model_behavior_score = behavior_score

    decisive: List[tuple] = []     # (score, code)
    supporting: List[tuple] = []   # (score, code)
    info: List[str] = []
    baseline = 0.0                 # ordinary, unremarkable contribution

    for code in hard_signals:
        decisive.append((100.0, code))

    if fingerprint_score >= BLOCK_AT:
        decisive.append((fingerprint_score, device_code or "automation_tool"))
    elif fingerprint_score >= DEVICE_SUPPORTING:
        supporting.append((fingerprint_score, "browser_unusual"))
    else:
        baseline = max(baseline, fingerprint_score)

    scripted = [code for hit, code in ((pointer_jumps, "pointer_jumps"), (instant_keys, "instant_keys"),
                                       (script_filled, "form_filled_by_script")) if hit]
    if len(scripted) >= 2 or (scripted and devtools_open):
        decisive.append((90.0, "scripted_input"))
    supporting += [(60.0, code) for code in scripted]
    if fields_at_once:
        decisive.append((92.0, "fields_filled_at_once"))
    if off_grid:
        supporting.append((55.0, "pointer_between_pixels"))

    if evidence == EVIDENCE_SUFFICIENT:
        if model_behavior_score >= BEHAVIOR_ALONE_BLOCK:
            decisive.append((model_behavior_score, "movement_bot_like"))
        elif behavior_score >= BLOCK_AT:
            supporting.append((behavior_score, "movement_suspicious"))
        else:
            baseline = max(baseline, behavior_score)

        # Two different people never produce the same rich movement vector,
        # but sparse sessions collide all the time - so only judged here.
        if duplicate_score >= 100.0:
            decisive.append((95.0, "replayed_session"))
        elif duplicate_score >= BLOCK_AT:
            supporting.append((duplicate_score, "similar_session"))

        if anomaly_score >= BLOCK_AT:
            info.append("movement_uncommon")
        baseline = max(baseline, min(anomaly_score, _ANOMALY_CAP))
    else:
        info.append(_EVIDENCE_REASON.get(evidence, "too_little_activity"))

    if network_score >= BLOCK_AT:
        supporting.append((network_score, "network_shared_or_hosted"))
    if velocity_score >= BLOCK_AT:
        supporting.append((velocity_score, "traffic_burst"))
    baseline = max(baseline, min(max(network_score, velocity_score), _SUPPORTING_CAP["traffic"]))

    groups = {_MESSAGES[code][1] for _, code in supporting}
    blocked = bool(decisive) or len(groups) >= 2

    decisive.sort(key=lambda s: -s[0])
    supporting.sort(key=lambda s: -s[0])
    reasons = [_reason(c, "decisive") for _, c in decisive]
    reasons += [_reason(c, "supporting") for _, c in supporting]
    if not blocked:  # what we could not judge explains an unsure verdict, not a block
        reasons += [_reason(c, "info") for c in info]

    if blocked:
        risk = max([BLOCK_AT] + [s for s, _ in decisive] + [s for s, _ in supporting])
        verdict = VERDICT_BOT
    else:
        capped = [min(s, _SUPPORTING_CAP[_MESSAGES[c][1]]) for s, c in supporting]
        risk = min(MAX_ALLOWED_SCORE, max([baseline] + capped))
        unsure = bool(supporting) or evidence != EVIDENCE_SUFFICIENT
        verdict = VERDICT_INCONCLUSIVE if unsure else VERDICT_HUMAN

    if not reasons:
        reasons = [_reason("nothing_suspicious", "info")]
    return Decision(
        action="block" if blocked else "allow",
        verdict=verdict,
        risk_score=risk,
        primary_signal=reasons[0]["code"],
        reasons=reasons[:4],
    )
