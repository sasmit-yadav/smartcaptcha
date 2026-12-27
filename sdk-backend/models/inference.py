"""Inference module for bot detection predictions with Risk Engine integration."""
import json
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

import joblib
import pandas as pd

from features.feature_columns import LEGACY_FEATURE_COLUMNS, V2_FEATURE_COLUMNS, V3_FEATURE_COLUMNS, V4_FEATURE_COLUMNS, V5_FEATURE_COLUMNS
from models import decision_policy
from models.risk_engine import create_risk_engine, RiskEngine

ROOT = Path(__file__).resolve().parents[1]


class BotDetector:
    """Bot detection model for inference with Risk Engine integration."""

    def __init__(self, model_path=None, scaler_path=None, metadata_path=None):
        # Prefer the newest artifact version that has actually been trained
        # (a model_comparison_*.json present). Falls back down the chain so a
        # deploy without v5 artifacts keeps serving v4/v3.
        artifacts_root = ROOT / "models" / "artifacts"
        artifacts_dir = artifacts_root / "v3"
        for version in ("v4", "v5"):
            candidate = artifacts_root / version
            if any(candidate.glob("model_comparison_*.json")):
                artifacts_dir = candidate
        if model_path is None:
            selected = self._selected_artifacts_from_latest_comparison(artifacts_dir)
            if selected:
                model_path = selected.get("model_path")
                scaler_path = scaler_path or selected.get("scaler_path")
                metadata_path = metadata_path or selected.get("metadata_path")
                print(f"Using selected model from latest comparison: {model_path}")
            else:
                model_files = list(artifacts_dir.glob("*random_forest*.pkl")) + list(
                    artifacts_dir.glob("*xgboost*.pkl")
                )
                if not model_files:
                    raise FileNotFoundError("No trained model found. Please train a model first.")
                model_path = max(model_files, key=lambda x: x.stat().st_mtime)
                print(f"Using latest model: {model_path}")

        if scaler_path is None:
            scaler_files = list(artifacts_dir.glob("scaler_*.pkl"))
            if not scaler_files:
                raise FileNotFoundError("No scaler found. Please train a model first.")
            scaler_path = max(scaler_files, key=lambda x: x.stat().st_mtime)
            print(f"Using latest scaler: {scaler_path}")

        self.model_path = Path(model_path)
        self.model = joblib.load(model_path)
        self.scaler = joblib.load(scaler_path)
        self.metadata = self._load_metadata(metadata_path)
        
        self.feature_columns = self._resolve_feature_columns()
        print(f"Loaded {len(self.feature_columns)} feature columns")
        
        # Filter incoming features to only use what the model expects
        print(f"[DEBUG] Will filter incoming features to match model's {len(self.feature_columns)} expected features")

        self.risk_engine = create_risk_engine()

        # Calibrated decision threshold from training (strategy doc Finding 2:
        # serving must consume this, not a hard-coded 0.50). Falls back to
        # 0.50 for older v3 artifacts that never recorded a calibrated value.
        self.decision_threshold = float(self.metadata.get("decision_threshold", 0.5))

        # Optional orthogonal anomaly-detection axis (human-only IsolationForest,
        # strategy doc §B.1/§B.7). Loaded if this model's metadata references one;
        # silently absent (anomaly axis contributes 0) for older artifacts.
        self.anomaly_forest = None
        self.anomaly_score_zero = None
        self.anomaly_score_block = None
        anomaly_meta = self.metadata.get("anomaly") or {}
        anomaly_model_path = anomaly_meta.get("model_path")
        if anomaly_model_path:
            # metadata records the ml-train absolute path; on a real deploy only
            # sdk-backend's copy exists. Prefer the local artifacts-dir copy by
            # filename, fall back to the recorded path (same-machine dev).
            local_anomaly = self.model_path.parent / Path(anomaly_model_path).name
            resolved = local_anomaly if local_anomaly.exists() else Path(anomaly_model_path)
            if resolved.exists():
                try:
                    self.anomaly_forest = joblib.load(resolved)
                    self.anomaly_score_zero = anomaly_meta.get("score_zero")
                    self.anomaly_score_block = anomaly_meta.get("score_block")
                    print(f"Loaded anomaly detector: {resolved}")
                except Exception as e:
                    print(f"Could not load anomaly detector {resolved}: {e}")

        print(f"BotDetector initialized with model: {model_path}")
        print(f"Feature count: {len(self.feature_columns)}")
        print(f"Decision threshold: {self.decision_threshold}")

    def _selected_artifacts_from_latest_comparison(self, artifacts_dir):
        comparison_files = list(artifacts_dir.glob("model_comparison_*.json"))
        if not comparison_files:
            return None
        comparison_path = max(comparison_files, key=lambda x: x.stat().st_mtime)
        try:
            with open(comparison_path) as f:
                comparison = json.load(f)
            best_model = comparison.get("best_model")
            if not best_model or best_model not in comparison:
                return None
            artifacts = comparison[best_model].get("artifacts")
            
            # Convert absolute or Windows-style paths to local paths in artifacts_dir if they exist there
            if artifacts:
                for key in ['model_path', 'scaler_path', 'metadata_path']:
                    if key in artifacts and artifacts[key]:
                        orig_path_str = artifacts[key]
                        # Extract the base filename cleanly handling both Windows and Unix slashes
                        filename = orig_path_str.replace('\\', '/').split('/')[-1]
                        local_file = artifacts_dir / filename
                        if local_file.exists():
                            artifacts[key] = str(local_file)
                        else:
                            # Fallback check if the original path exists on the host
                            try:
                                if not Path(orig_path_str).exists():
                                    return None
                            except Exception:
                                return None
            return artifacts
        except Exception as exc:
            print(f"Could not read comparison artifact {comparison_path}: {exc}")
            return None

    def _load_metadata(self, metadata_path):
        if metadata_path:
            path = Path(metadata_path)
            if path.exists():
                try:
                    with open(path, encoding="utf-8") as f:
                        return json.load(f)
                except Exception as e:
                    print(f"Error loading metadata from {metadata_path}: {e}")
            else:
                print(f"Metadata path does not exist: {metadata_path}")
            return {}

        stem_parts = self.model_path.stem.split("_")
        if len(stem_parts) >= 3:
            model_name = "_".join(stem_parts[:-2])
            timestamp = "_".join(stem_parts[-2:])
            candidate = self.model_path.with_name(f"{model_name}_metadata_{timestamp}.json")
            if candidate.exists():
                try:
                    with open(candidate, encoding="utf-8") as f:
                        return json.load(f)
                except Exception as e:
                    print(f"Error loading candidate metadata: {e}")
        return {}

    def _resolve_feature_columns(self):
        if "feature_columns" in self.metadata:
            return list(self.metadata["feature_columns"])

        expected_features = getattr(self.model, "n_features_in_", None) or getattr(self.scaler, "n_features_in_", None)
        if expected_features == len(V5_FEATURE_COLUMNS):
            return V5_FEATURE_COLUMNS
        if expected_features == len(V4_FEATURE_COLUMNS):
            return V4_FEATURE_COLUMNS
        if expected_features == len(V3_FEATURE_COLUMNS):
            return V3_FEATURE_COLUMNS
        if expected_features == len(V2_FEATURE_COLUMNS):
            return V2_FEATURE_COLUMNS
        if expected_features == len(LEGACY_FEATURE_COLUMNS):
            return LEGACY_FEATURE_COLUMNS

        if hasattr(self.scaler, "feature_names_in_"):
            return list(self.scaler.feature_names_in_)
        if hasattr(self.model, "feature_names_in_"):
            return list(self.model.feature_names_in_)

        return V2_FEATURE_COLUMNS

    def _validate_features(self, features: Dict[str, Any], fingerprint_data: Optional[Dict[str, Any]] = None) -> pd.DataFrame:
        merged_features = features.copy()
        if fingerprint_data:
            for field in ["webdriver_flag"]:
                if field in fingerprint_data:
                    merged_features[field] = fingerprint_data[field]
        prepared = {column: merged_features.get(column, 0) for column in self.feature_columns}
        return pd.DataFrame([prepared], columns=self.feature_columns).fillna(0)

    def _rule_risk_boost(self, features: Dict[str, Any]) -> float:
        """Deterministic guardrail for obvious / stealth automation signatures.

        Keep human short-form fills (type a few fields, submit) under the
        block line. Computer-use / teleport rules must fire on *stacked*
        evidence — sparse pre-click samples alone are common when a real
        user pauses, then clicks a nearby field.
        """
        boost = 0.0
        event_count = float(features.get("event_count", 0) or 0)
        duration = float(features.get("session_duration", 0) or 0)
        key_count = float(features.get("key_count", 0) or 0)
        click_count = float(features.get("click_count", 0) or 0)
        mouse_ratio = float(features.get("mouse_event_ratio", 0) or 0)
        path_efficiency = float(features.get("mouse_path_efficiency", 0) or 0)
        std_iki = float(features.get("std_iki", 0) or 0)
        click_std = float(features.get("click_interval_std", 0) or 0)
        tremor = float(features.get("mouse_tremor_band_ratio", -1) or -1)
        powerlaw_r2 = float(features.get("mouse_powerlaw_r2", 0) or 0)
        movement_entropy = float(features.get("movement_entropy", 0) or 0)
        jerk_std = float(features.get("mouse_jerk_std", 0) or 0)
        curvature_std = float(features.get("mouse_curvature_std", 0) or 0)

        if duration and event_count / duration > 35:
            boost += 0.10
        # Ghost click-only sessions (no typing). Real short forms almost
        # always have key events — do not punish "hello" + submit.
        if event_count < 5 and click_count >= 2 and key_count == 0:
            boost += 0.12
        if key_count >= 8 and std_iki < 8:
            boost += 0.12
        if click_count >= 3 and click_std < 15:
            boost += 0.10
        # Keyboard-heavy humans have low mouse ratio; only flag when there
        # is essentially no mouse *and* no typing either.
        if click_count > 0 and mouse_ratio < 0.08 and key_count == 0:
            boost += 0.10
        if path_efficiency > 0.98 and event_count >= 10:
            boost += 0.08

        # Stealth Bezier / ghost-cursor fingerprints (webdriver may be hidden).
        # Too-perfect power-law fit with long paths is rare in real hands.
        if powerlaw_r2 > 0.97 and event_count >= 40 and path_efficiency > 0.85:
            boost += 0.18
        # Valid tremor sample rate but near-zero physiological tremor band.
        if 0.0 <= tremor < 0.02 and event_count >= 40:
            boost += 0.15
        # Extremely low path entropy with lots of mouse events → scripted curve.
        if movement_entropy > 0 and movement_entropy < 0.35 and event_count >= 80:
            boost += 0.12
        # Synthetic high-frequency jitter without human tremor spectrum.
        if jerk_std > 200_000 and 0.0 <= tremor < 0.05 and event_count >= 40:
            boost += 0.20
        # Near-constant curvature segments (Bezier control-point regularity).
        if 0 < curvature_std < 0.15 and event_count >= 60 and path_efficiency > 0.7:
            boost += 0.10

        # --- Computer-use / vision-agent kinematics (V6 client features) ---
        # Require stacked evidence. Independent additive hits false-positive
        # on normal form fills (click name → type → click email → submit).
        teleport = float(features.get("click_teleport_ratio", 0) or 0)
        pre_moves = float(features.get("avg_pre_click_moves", -1) or -1)
        gap_cv = float(features.get("inter_click_gap_cv", -1) or -1)
        long_gap = float(features.get("long_gap_ratio", 0) or 0)
        min_path = float(features.get("min_pre_click_path", -1) or -1)

        if click_count >= 3:
            teleport_hit = teleport >= 0.75
            sparse_approach = 0 <= pre_moves < 1.5
            tiny_path = 0 <= min_path < 12
            regular_llm_gaps = long_gap >= 0.55 and 0 <= gap_cv < 0.28
            sparse_mouse = mouse_ratio < 0.20 and teleport >= 0.55
            evidence = sum(
                (
                    teleport_hit,
                    sparse_approach,
                    tiny_path,
                    regular_llm_gaps,
                    sparse_mouse,
                )
            )
            if evidence >= 3:
                boost += 0.40
            elif teleport_hit and regular_llm_gaps:
                boost += 0.30
            elif teleport_hit and sparse_mouse and (sparse_approach or tiny_path):
                boost += 0.28

        return min(boost, 0.65)

    def predict_session(self, features: Dict[str, Any],
                       fingerprint_data: Optional[Dict[str, Any]] = None,
                       network_score: float = 0.0,
                       project_id: Optional[str] = None,
                       session_id: Optional[str] = None,
                       velocity_score: float = 0.0,
                       hard_signals: Iterable[str] = ()) -> Dict[str, Any]:
        """
        Predict bot risk for a session, combining the ML model's behavioral
        prediction with rule-based fingerprint signals (see RiskEngine).

        Args:
            features: Behavioral features dictionary
            fingerprint_data: Optional fingerprint data (webdriver_flag, user_agent, has_touch, platform)
            network_score: Optional 0-100 network-layer risk (IP/ASN + JA4),
                computed by the route from request headers via
                core/network_signals.evaluate_network. Defaults to 0 so
                callers without request context (offline/batch, tests) and
                deployments with no edge behave identically to before.
            project_id: Optional, scopes replay-detection (core/replay_detection)
                comparisons to sessions on the same project. Omitted -> no
                replay check is made (duplicate_score stays 0).
            session_id: Optional, excludes self-matches when the same session
                is scored more than once (e.g. repeated predict calls as more
                events accumulate).
            velocity_score: Optional 0-100 request-rate risk (core/velocity).
            hard_signals: Codes of decisive evidence found by the route, e.g.
                'honeypot_filled' or 'non_browser_client'.

        Returns:
            Public fields (action, verdict, risk_score, behavior_score,
            fingerprint_score, confidence) plus 'details': every axis score,
            the deciding signal and the reasons. The route decides who may
            see 'details'.
        """
        feature_df = self._validate_features(features, fingerprint_data)
        features_scaled = self.scaler.transform(feature_df)
        model_probability = float(self.model.predict_proba(features_scaled)[0, 1])
        rule_boost = self._rule_risk_boost(features)
        bot_probability = min(1.0, model_probability + rule_boost)

        raw_anomaly_score = None
        if self.anomaly_forest is not None:
            raw_anomaly_score = float(self.anomaly_forest.decision_function(features_scaled)[0])

        fingerprint_data = fingerprint_data or {}
        evidence = decision_policy.assess_evidence(features, fingerprint_data)
        judged = evidence == decision_policy.EVIDENCE_SUFFICIENT
        scripted = decision_policy.assess_scripted_input(features, evidence)

        # Replay-trace detection (strategy doc Part D.2): compare this
        # session's scaled feature vector against recent sessions on the same
        # project. A near-duplicate from a *different* session is the one
        # signal available against a faithfully-replayed real human
        # recording, since the recording reproduces identical features every
        # time — see core/replay_detection module docstring.
        from core.replay_detection import record_and_score as replay_record_and_score
        replay_result = replay_record_and_score(
            project_id, session_id, features_scaled[0].tolist()
        ) if judged else None

        risk_result = self.risk_engine.evaluate_session(
            ml_probability=bot_probability,
            webdriver_flag=fingerprint_data.get('webdriver_flag', False),
            user_agent=fingerprint_data.get('user_agent', ''),
            has_touch=fingerprint_data.get('has_touch', False),
            platform=fingerprint_data.get('platform', ''),
            decision_threshold=self.decision_threshold,
            raw_anomaly_score=raw_anomaly_score,
            anomaly_score_zero=self.anomaly_score_zero,
            anomaly_score_block=self.anomaly_score_block,
            network_score=network_score,
            duplicate_score=replay_result.duplicate_score if replay_result else 0.0,
            automation_score=float(fingerprint_data.get('automation_score', 0) or 0),
            automation_signals=fingerprint_data.get('automation_signals') or [],
            model_probability=model_probability,
            velocity_score=velocity_score,
            evidence=evidence,
            hard_signals=hard_signals,
            input_checks=scripted,
        )

        overall_risk = risk_result['overall_risk']
        # Distance from the 50-point decision boundary — how far this
        # session sits from the allow/block cutoff, not a statistical
        # confidence interval.
        confidence = round(min(1.0, abs(overall_risk - 50) / 50), 4)

        def rounded(value):
            return None if value is None else round(value, 2)

        return {
            "action": risk_result['decision'],
            "verdict": risk_result['verdict'],
            "risk_score": int(round(overall_risk)),
            "behavior_score": rounded(risk_result['behavior_score']),
            "fingerprint_score": rounded(risk_result['fingerprint_score']),
            "confidence": confidence,
            "details": {
                "evidence": risk_result['evidence'],
                "primary_signal": risk_result['primary_signal'],
                "reasons": risk_result['reasons'],
                "scores": {
                    "behavior": rounded(risk_result['behavior_score']),
                    "device": rounded(risk_result['fingerprint_score']),
                    "anomaly": rounded(risk_result['anomaly_score']),
                    "traffic": rounded(risk_result['network_score']),
                    "replay": rounded(risk_result['duplicate_score']),
                },
            },
        }

    def predict_batch(self, features_list):
        return [self.predict_session(features) for features in features_list]


def predict_session(features: Dict[str, Any], model_path=None, scaler_path=None) -> Dict[str, Any]:
    detector = BotDetector(model_path, scaler_path)
    return detector.predict_session(features)


if __name__ == "__main__":
    bot_features = {
        "avg_mouse_vel": 250.0,
        "std_mouse_vel": 5.0,
        "max_mouse_vel": 260.0,
        "total_distance": 500.0,
        "avg_angle_change": 0.0,
        "click_count": 5,
        "avg_click_interval": 500,
        "avg_iki": 100,
        "std_iki": 0.0,
        "avg_hold": 50,
        "scroll_count": 0,
        "avg_scroll_vel": 0.0,
        "session_duration": 10.0,
        "event_count": 20,
    }
    print(predict_session(bot_features))
