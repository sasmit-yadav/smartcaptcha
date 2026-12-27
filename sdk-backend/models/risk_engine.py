"""Risk Engine - combines the ML model's behavioral prediction with rule-based fingerprint signals."""
from typing import Dict, Iterable, Optional

from models import decision_policy

# A real browser never puts these in its own user agent.
_HEADLESS_UA = ('headless', 'phantomjs', 'selenium', 'webdriver')

# Software graphics alone: remote desktops, virtual machines and old laptops
# without a supported GPU all report it, so it is a hint and not proof.
_SOFTWARE_GL = 'coherence_webgl_software'
_SOFTWARE_GL_SCORE = 35.0
# Client weights of the mild mismatches (sdk/src/core/automation.ts), needed to
# re-total a report in which software graphics was scored as strong evidence.
_SOFT_SIGNAL_POINTS = {
    'coherence_chrome_ua_no_chrome_obj': 25.0,
    'coherence_chrome_vendor_mismatch': 20.0,
    'coherence_webgl_missing': 15.0,
    'coherence_hardware_concurrency': 20.0,
    'coherence_device_memory': 15.0,
    'coherence_mobile_ua_no_touch': 25.0,
    'coherence_zero_outer_viewport': 30.0,
    'coherence_chrome_no_plugins': 10.0,
    'coherence_emulated_window': 40.0,
}


class RiskEngine:
    """
    Scores each signal, then hands them to models/decision_policy.py.

    The scores say how unusual a session is on each axis; the policy says
    whether that is enough to block a visitor. They are kept apart on purpose:
    an axis can be fully lit up (a whole office behind one IP address) without
    that being evidence against the person in front of the screen.
    """

    def calculate_behavior_score(self, ml_probability: float,
                                  decision_threshold: float = 0.5) -> float:
        """
        ML model's calibrated bot probability (0-1), scaled to 0-100 so that
        `decision_threshold` maps exactly to the 50-point block boundary.

        This is the fix for the train/serve threshold skew (strategy doc
        Finding 2): the model's metadata records the threshold it was
        actually tuned at (e.g. 0.24 on calibrated probabilities), but a
        flat `probability * 100` scale silently reverts to blocking only at
        probability >= 0.50 regardless of what the model was tuned for.
        Piecewise-linear remap:
          - probability in [0, threshold]   -> score in [0, 50]
          - probability in [threshold, 1]   -> score in [50, 100]
        Monotonic, and `probability == decision_threshold` always scores
        exactly 50 (the actual block/allow boundary), whatever the
        threshold is.
        """
        threshold = min(max(decision_threshold, 1e-6), 1 - 1e-6)
        if ml_probability <= threshold:
            return (ml_probability / threshold) * 50.0
        return 50.0 + ((ml_probability - threshold) / (1 - threshold)) * 50.0

    def calculate_fingerprint_score(self,
                                     webdriver_flag: bool,
                                     user_agent: str,
                                     has_touch: bool,
                                     platform: str,
                                     automation_score: float = 0.0,
                                     automation_signals: Optional[list] = None) -> float:
        """
        Rule-based risk score (0-100) from browser/device signals.
        Not model-derived — a fixed set of known automation tells.

        `automation_score` comes from client-side stealth probes (spoofed
        navigator.webdriver getter, Playwright globals, CDP Runtime.enable
        leak). Real Chrome never needs these probes to fire; a stealth kit
        that hides webdriver almost always trips at least one.

        CDP-only signals are inconclusive industry-wide (Chrome 2025+ and
        CDP-minimal drivers often never trip the classic Runtime.enable
        leak). A CDP hit alone is capped below the block threshold; silence
        is never treated as proof of humanity.

        `coherence_*` signals (UA↔engine↔WebGL↔platform) are medium-weight
        anti-detect tells — not capped like CDP.
        """
        risk_score = 0.0
        effective_automation = self._effective_automation_score(
            automation_score, automation_signals
        )

        # WebDriver flag is the strongest indicator - decisive on its own.
        if webdriver_flag:
            risk_score += 100.0

        # Client stealth / coherence probes — treat high *decisive* scores as block-worthy.
        if effective_automation >= 50:
            risk_score = max(risk_score, min(100.0, float(effective_automation)))
        elif effective_automation > 0:
            # Soft / inconclusive contribution (e.g. CDP-only or mild coherence).
            risk_score = max(risk_score, float(effective_automation))

        # Known automation tools in the user agent.
        suspicious_ua_patterns = ('phantom', 'chromeless', 'automation')
        ua_lower = (user_agent or '').lower()
        if any(pattern in ua_lower for pattern in _HEADLESS_UA):
            risk_score = max(risk_score, 90.0)
        elif any(pattern in ua_lower for pattern in suspicious_ua_patterns):
            risk_score += 30.0

        # Claims to be mobile but has no touch support.
        if not has_touch and 'mobile' in ua_lower:
            risk_score += 10.0

        # Server-side UA ↔ platform coherence (forgeable but still useful).
        plat = (platform or '').lower()
        if plat:
            if 'win' in plat and ('mac os x' in ua_lower or 'macintosh' in ua_lower):
                risk_score = max(risk_score, 55.0)
            if 'mac' in plat and 'windows nt' in ua_lower:
                risk_score = max(risk_score, 55.0)
            # A phone user agent on Windows is a spoof, but it is also what a
            # developer sees in DevTools device mode - supporting only.
            if plat.startswith('win') and ('android' in ua_lower or 'iphone' in ua_lower):
                risk_score = max(risk_score, 45.0)

        return min(risk_score, 100.0)

    @staticmethod
    def _effective_automation_score(automation_score: float,
                                    automation_signals: Optional[list]) -> float:
        """Cap inconclusive CDP-only evidence below the block threshold.

        Coherence and classic stealth signals remain uncapped (client score).
        """
        score = float(automation_score or 0)
        if score <= 0:
            return 0.0
        signals = [str(s) for s in (automation_signals or [])]
        if not signals:
            return score
        decisive = [
            s for s in signals
            if not s.startswith('cdp_') and s != 'cdp_runtime_enable'
        ]
        cdp_only = any(s.startswith('cdp_') or s == 'cdp_runtime_enable' for s in signals) and not decisive
        if cdp_only:
            # Industry: CDP leak alone is soft evidence (≤35 < block@50).
            return min(score, 35.0)
        others = [s for s in decisive if s != _SOFTWARE_GL]
        if len(others) < len(decisive) and all(s in _SOFT_SIGNAL_POINTS for s in others):
            total = _SOFTWARE_GL_SCORE + sum(_SOFT_SIGNAL_POINTS[s] for s in set(others))
            # Same stacking rule the client applies: one or two mild tells
            # stay soft, three or more together are allowed to block.
            return min(100.0, total) if len(set(others)) >= 2 and total >= 55 else min(total, 45.0)
        return score

    def calculate_anomaly_score(self, raw_anomaly_score: Optional[float],
                                 score_zero: Optional[float],
                                 score_block: Optional[float]) -> float:
        """
        Map an IsolationForest decision_function() output to 0-100.

        `score_zero` (median human score) -> 0 points.
        `score_block` (the calibration anchor picked at train time, more
        anomalous than every training human) -> 50 points (the block
        boundary). Scores below `score_block` extrapolate linearly past 100
        (clamped). Returns 0.0 if any anchor is missing (no anomaly detector
        loaded) — the axis simply contributes nothing rather than erroring.
        """
        if raw_anomaly_score is None or score_zero is None or score_block is None:
            return 0.0
        span = score_zero - score_block
        if span <= 0:
            return 0.0
        points = (score_zero - raw_anomaly_score) / span * 50.0
        return float(min(max(points, 0.0), 100.0))

    @staticmethod
    def device_reason(webdriver_flag: bool, user_agent: str,
                      automation_signals: Optional[list]) -> str:
        """Which plain-language reason describes a decisive device score."""
        signals = [str(s) for s in (automation_signals or [])]
        if any(s.startswith(('webdriver_', 'global:', 'document:')) for s in signals):
            return 'automation_tool'
        if 'input_not_from_device' in signals:
            return 'input_not_from_device'
        if any(p in (user_agent or '').lower() for p in _HEADLESS_UA):
            return 'headless_browser'
        if any(s.startswith('coherence_') for s in signals):
            return 'browser_mismatch'
        return 'automation_tool' if webdriver_flag else 'browser_mismatch'

    def evaluate_session(self,
                          ml_probability: float,
                          webdriver_flag: bool = False,
                          user_agent: str = '',
                          has_touch: bool = False,
                          platform: str = '',
                          decision_threshold: float = 0.5,
                          raw_anomaly_score: Optional[float] = None,
                          anomaly_score_zero: Optional[float] = None,
                          anomaly_score_block: Optional[float] = None,
                          network_score: float = 0.0,
                          duplicate_score: float = 0.0,
                          automation_score: float = 0.0,
                          automation_signals: Optional[list] = None,
                          model_probability: Optional[float] = None,
                          velocity_score: float = 0.0,
                          evidence: str = decision_policy.EVIDENCE_SUFFICIENT,
                          hard_signals: Iterable[str] = (),
                          input_checks: Optional[Dict[str, bool]] = None) -> Dict:
        """Full risk evaluation for a session: component scores + decision.

        `ml_probability` includes the hand-written rules; `model_probability`
        is the trained model alone (defaults to the same value).
        `evidence` comes from decision_policy.assess_evidence. When it is not
        'sufficient' the behaviour score is None, because the model was not
        trained on that kind of session and its number would mean nothing.
        `input_checks` comes from decision_policy.assess_scripted_input.
        """
        behavior_score = self.calculate_behavior_score(ml_probability, decision_threshold)
        model_score = behavior_score if model_probability is None else (
            self.calculate_behavior_score(model_probability, decision_threshold))
        fingerprint_score = self.calculate_fingerprint_score(
            webdriver_flag, user_agent, has_touch, platform,
            automation_score, automation_signals,
        )
        anomaly_score = self.calculate_anomaly_score(
            raw_anomaly_score, anomaly_score_zero, anomaly_score_block
        )
        decision = decision_policy.decide(
            behavior_score=behavior_score,
            model_behavior_score=model_score,
            evidence=evidence,
            fingerprint_score=fingerprint_score,
            device_code=self.device_reason(webdriver_flag, user_agent, automation_signals),
            anomaly_score=anomaly_score,
            network_score=network_score,
            velocity_score=velocity_score,
            duplicate_score=duplicate_score,
            hard_signals=hard_signals,
            **(input_checks or {}),
            devtools_open='cdp_runtime_enable' in (automation_signals or []),
        )
        judged = evidence == decision_policy.EVIDENCE_SUFFICIENT
        return {
            'behavior_score': behavior_score if judged else None,
            'fingerprint_score': fingerprint_score,
            'anomaly_score': anomaly_score if judged else None,
            'network_score': max(network_score, velocity_score),
            'duplicate_score': duplicate_score if judged else None,
            'overall_risk': decision.risk_score,
            'decision': decision.action,
            'verdict': decision.verdict,
            'primary_signal': decision.primary_signal,
            'reasons': decision.reasons,
            'evidence': evidence,
        }


def create_risk_engine() -> RiskEngine:
    """Factory function to create a RiskEngine instance."""
    return RiskEngine()
