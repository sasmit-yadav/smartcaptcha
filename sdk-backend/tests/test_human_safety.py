"""People must not be blocked for things they do not control.

Each test is a real situation in which an earlier version blocked visitors:
shared WiFi, a VPN, a traffic spike, a phone, keyboard-only use, a remote
desktop. The second half checks that the relief did not open the door to bots.
"""
import os
import random
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "postgresql://unused:unused@localhost/unused")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-that-is-at-least-32-bytes")

from core import replay_detection, velocity  # noqa: E402
from core.network_signals import evaluate_network  # noqa: E402
from models import decision_policy as policy  # noqa: E402
from models.decision_policy import assess_evidence, assess_scripted_input, decide  # noqa: E402
from models.risk_engine import RiskEngine  # noqa: E402

DESKTOP = {"user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/143.0.0.0", "platform": "Win32"}
PHONE = {"user_agent": "Mozilla/5.0 (Linux; Android 10; K) Chrome/143.0.0.0 Mobile Safari/537.36",
         "platform": "Linux armv81", "has_touch": True}
CLEAN = dict(behavior_score=20.0, anomaly_score=10.0)


@pytest.fixture(autouse=True)
def _clean_windows():
    velocity.reset()
    replay_detection.reset()


@pytest.fixture(scope="module")
def detector():
    """The real trained model, exactly as production loads it."""
    from models.inference import BotDetector
    return BotDetector()


# --------------------------------------------------------------- people

def test_shared_wifi_never_blocks_on_its_own():
    """120 people behind one office IP inside five minutes."""
    for person in range(120):
        vel = velocity.record_and_score("49.36.10.7", f"browser-{person % 25}", scope="shop")
        assert decide(velocity_score=vel.velocity_score, **CLEAN).action == "allow"
    assert vel.velocity_score >= 50  # it is noticed, it just is not enough


@pytest.mark.parametrize("org", ["DigitalOcean, LLC", "M247 Europe SRL", "Cloudflare, Inc.", "Akamai Technologies"])
def test_vpn_or_private_relay_never_blocks_on_its_own(org):
    net = evaluate_network({"user-agent": DESKTOP["user_agent"], "cf-ray": "x",
                            "cf-connecting-ip": "49.36.10.9", "x-vp-cf-asn": "1", "x-vp-cf-as-org": org})
    assert decide(network_score=net.network_score, **CLEAN).action == "allow"


def test_company_vpn_with_many_people_counts_as_one_fact():
    d = decide(network_score=60, velocity_score=100, **CLEAN)
    assert d.action == "allow"
    assert d.verdict == policy.VERDICT_INCONCLUSIVE


def test_one_projects_traffic_does_not_affect_another():
    for _ in range(200):
        velocity.record_and_score("49.36.10.7", "ua", scope="busy-shop")
    assert velocity.record_and_score("49.36.10.7", "ua", scope="small-blog").velocity_score == 0


def test_unusual_movement_alone_never_blocks():
    d = decide(behavior_score=30, anomaly_score=100)
    assert (d.action, d.verdict) == ("allow", policy.VERDICT_HUMAN)


def test_first_real_person_on_the_demo_is_called_human():
    """Typed by hand on 2026-12-27: movement 99 with the rules, trained model below 85."""
    d = decide(behavior_score=99, model_behavior_score=84)
    assert (d.action, d.verdict, d.primary_signal) == ("allow", policy.VERDICT_HUMAN, "movement_uncommon")


@pytest.mark.parametrize("other", [
    {}, {"network_score": 60}, {"velocity_score": 100}, {"fingerprint_score": 45}, {"anomaly_score": 100},
    {"instant_keys": True}, {"off_grid": True},
])
def test_movement_score_never_turns_an_allow_into_a_block(other):
    """A real person can score 99, so movement must not tip the balance either."""
    assert decide(behavior_score=0, **other).action == "allow"
    assert decide(behavior_score=100, **other).action == "allow"


def test_remote_desktop_without_a_graphics_card_is_not_blocked():
    engine = RiskEngine()
    r = engine.evaluate_session(0.04, decision_threshold=0.6, **DESKTOP,
                                automation_score=55, automation_signals=["coherence_webgl_software"])
    assert r["decision"] == "allow"
    assert r["fingerprint_score"] == 35


def _phone_session(rng):
    taps, keys, seconds = rng.randint(8, 16), rng.randint(0, 20), rng.uniform(6, 20)
    return {"session_duration": seconds, "event_count": taps + keys, "click_count": rng.randint(2, 4),
            "key_count": keys, "avg_click_interval": rng.uniform(1500, 4000), "event_rate": (taps + keys) / seconds,
            "scroll_count": 2, "mouse_tremor_band_ratio": -1, "mouse_tremor_peak_freq": -1,
            "key_dwell_count": keys, "key_dwell_instant": keys}  # phone keyboards release instantly


def _keyboard_session(rng):
    keys = rng.randint(25, 60)
    return {"session_duration": keys * 0.24, "event_count": 2 * keys, "key_count": keys, "std_iki": 90,
            "avg_iki": 200, "avg_hold": 95, "hold_std": 25, "mouse_tremor_band_ratio": -1,
            "key_dwell_count": keys, "key_dwell_instant": 0}


@pytest.mark.parametrize("make,fingerprint", [(_phone_session, PHONE), (_keyboard_session, DESKTOP)])
def test_phone_and_keyboard_users_are_not_judged_by_a_mouse_model(detector, make, fingerprint):
    rng = random.Random(7)
    for person in range(25):
        r = detector.predict_session(make(rng), fingerprint, project_id="p", session_id=f"s{person}")
        assert (r["action"], r["verdict"]) == ("allow", policy.VERDICT_INCONCLUSIVE)
        assert r["risk_score"] < 50
        assert r["behavior_score"] is None


def test_page_just_opened_is_inconclusive(detector):
    r = detector.predict_session({}, DESKTOP, project_id="p", session_id="s")
    assert (r["action"], r["verdict"]) == ("allow", policy.VERDICT_INCONCLUSIVE)
    assert r["details"]["primary_signal"] == "no_activity"


# --------------------------------------------------------------- bots

@pytest.mark.parametrize("signal", ["honeypot_filled", "non_browser_client", "edge_definite_bot"])
def test_hard_evidence_blocks_even_without_activity(signal):
    d = decide(hard_signals=[signal], evidence="none")
    assert (d.action, d.verdict, d.primary_signal) == ("block", policy.VERDICT_BOT, signal)


def test_very_sure_model_says_not_sure_instead_of_bot():
    d = decide(behavior_score=90)
    assert (d.action, d.verdict, d.primary_signal) == ("allow", policy.VERDICT_INCONCLUSIVE, "movement_bot_like")


def test_two_different_kinds_of_evidence_block_together():
    assert decide(instant_keys=True, network_score=60).action == "block"
    assert decide(instant_keys=True, fingerprint_score=45).action == "block"
    assert decide(fingerprint_score=45, velocity_score=80, evidence="touch").action == "block"


def test_headless_browser_blocks_without_other_evidence():
    r = RiskEngine().evaluate_session(0.0, user_agent="Mozilla/5.0 HeadlessChrome/143.0.0.0", platform="Win32")
    assert (r["decision"], r["primary_signal"]) == ("block", "headless_browser")


def test_jumping_pointer_and_instant_keys_block_together_but_not_alone():
    both = assess_scripted_input({"travel_click_count": 2, "travel_click_jumps": 2,
                                  "key_dwell_count": 20, "key_dwell_instant": 20}, "keyboard")
    assert {k for k, hit in both.items() if hit} == {"pointer_jumps", "instant_keys"}
    assert decide(evidence="keyboard", **both).primary_signal == "scripted_input"
    assert decide(evidence="keyboard", pointer_jumps=True).verdict == policy.VERDICT_INCONCLUSIVE
    assert decide(evidence="keyboard", instant_keys=True).action == "allow"


def test_script_filled_form_needs_a_second_hint():
    """A password manager and a pointer already resting on the button is human."""
    hit = assess_scripted_input({"scripted_fields": 3, "first_click_unmoved": True}, "none")
    assert hit["script_filled"]
    assert decide(evidence="none", **hit).verdict == policy.VERDICT_INCONCLUSIVE
    assert decide(evidence="none", devtools_open=True, **hit).action == "block"
    assert not assess_scripted_input({"scripted_fields": 3, "first_click_unmoved": False}, "none")["script_filled"]


def test_several_fields_filled_in_the_same_second_block_alone():
    hit = assess_scripted_input({"field_burst": 3}, "none")
    decision = decide(evidence="none", **hit)
    assert decision.primary_signal == "fields_filled_at_once"
    assert "no_activity" not in [r["code"] for r in decision.reasons]
    assert not assess_scripted_input({"field_burst": 3}, "touch")["fields_at_once"]


def test_pointer_between_pixels_only_ever_supports():
    hit = assess_scripted_input({"grid_moves": 100, "grid_moves_off": 90}, "sufficient")
    assert decide(behavior_score=30, **hit).verdict == policy.VERDICT_INCONCLUSIVE
    assert decide(**{**hit, "instant_keys": True}).action == "allow"  # same group: behaviour
    assert decide(fingerprint_score=40, **hit).action == "block"
    assert not assess_scripted_input({"grid_moves": 100, "grid_moves_off": 3}, "sufficient")["off_grid"]


def test_developer_with_devtools_open_is_not_blocked():
    assert decide(devtools_open=True, fingerprint_score=30, velocity_score=80, **CLEAN).action == "allow"


def test_replayed_mouse_recording_blocks(detector):
    rng = random.Random(1)
    recording = {c: rng.uniform(0, 5) for c in detector.feature_columns}
    recording.update(event_count=200, mouse_event_ratio=0.6, session_duration=12, webdriver_flag=0,
                     touch_event_count=0)
    detector.predict_session(recording, DESKTOP, project_id="p", session_id="original")
    r = detector.predict_session(recording, DESKTOP, project_id="p", session_id="copy")
    assert r["action"] == "block"
    assert "replayed_session" in [x["code"] for x in r["details"]["reasons"]]


# --------------------------------------------------------------- contract

def test_score_and_action_always_agree():
    rng = random.Random(3)
    for _ in range(3000):
        d = decide(behavior_score=rng.uniform(0, 100), fingerprint_score=rng.uniform(0, 100) * rng.randint(0, 1),
                   anomaly_score=rng.uniform(0, 100), network_score=rng.choice([0, 20, 55, 60, 100]),
                   velocity_score=rng.uniform(0, 100), duplicate_score=rng.choice([0, 0, 60, 100]),
                   evidence=rng.choice(["sufficient", "touch", "keyboard", "too_little", "none"]),
                   pointer_jumps=rng.random() < 0.2, instant_keys=rng.random() < 0.2)
        assert (round(d.risk_score) >= 50) == (d.action == "block") == (d.verdict == policy.VERDICT_BOT)
        assert 0 <= d.risk_score <= 100 and d.reasons and d.primary_signal == d.reasons[0]["code"]


def test_evidence_needs_enough_mouse_movement():
    base = {"event_count": 100, "session_duration": 10}
    assert assess_evidence({**base, "mouse_event_ratio": 0.5}, DESKTOP) == "sufficient"
    assert assess_evidence({**base, "mouse_event_ratio": 0.5}, PHONE) == "touch"
    assert assess_evidence({**base, "mouse_event_ratio": 0.05}, DESKTOP) == "too_little"
    assert assess_evidence({**base, "mouse_event_ratio": 0.05, "key_count": 30}, DESKTOP) == "keyboard"
