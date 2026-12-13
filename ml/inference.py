"""Unified 3-Layer Hybrid AI Inference Engine (shared by AWS Lambda & Local Cloud Mirror).

Layer 1: Personalized Early Deterioration Risk & Anomaly Predictor (HistGradientBoosting + IsolationForest)
Layer 2: Single-Lead ECG Rhythm Classifier (ONNX 1D-CNN when available, else RandomForest ECG rhythm model)
Layer 3: Clinical Context Explainer (Amazon Bedrock in AWS eu-central-1, with deterministic clinical fallback)
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
from typing import Any, Dict, List, Optional

import joblib
import numpy as np

from ml.features import (
    ECG_RHYTHM_CLASSES,
    RISK_CLASS_LABELS,
    extract_ecg_rhythm_features,
    extract_risk_features,
    preprocess_ecg_for_cnn,
)

logger = logging.getLogger(__name__)

DEFAULT_ARTIFACTS_DIR = os.path.join(os.path.dirname(__file__), "artifacts")
DISCLAIMER_TEXT = (
    "AI wellness & early-risk estimation only — not a certified medical diagnosis. "
    "In an emergency, call 112 or seek immediate medical care."
)


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits)
    exps = np.exp(shifted)
    return exps / np.sum(exps)


class VitalGuardAiEngine:
    """Runs all 3 AI layers seamlessly both on AWS Lambda (with S3/Bedrock) and locally."""

    def __init__(
        self,
        artifacts_dir: str = DEFAULT_ARTIFACTS_DIR,
        bedrock_enabled: Optional[bool] = None,
        bedrock_model_id: Optional[str] = None,
        aws_region: Optional[str] = None,
    ) -> None:
        self.artifacts_dir = artifacts_dir
        self.bedrock_enabled = (
            bedrock_enabled
            if bedrock_enabled is not None
            else os.environ.get("BEDROCK_ENABLED", "false").lower() == "true"
        )
        self.bedrock_model_id = bedrock_model_id or os.environ.get(
            "BEDROCK_MODEL_ID", "eu.amazon.nova-lite-v1:0"
        )
        self.aws_region = aws_region or os.environ.get("AWS_REGION", "eu-central-1")

        self._risk_bundle: Optional[Dict[str, Any]] = None
        self._ecg_rf_bundle: Optional[Dict[str, Any]] = None
        self._ecg_onnx_session = None

        self._load_models()

    def _load_models(self) -> None:
        risk_path = os.path.join(self.artifacts_dir, "risk_model.joblib")
        if os.path.exists(risk_path):
            self._risk_bundle = joblib.load(risk_path)
            logger.info("Loaded Layer 1 Risk model from %s", risk_path)

        # Prefer ONNX 1D-CNN if present & onnxruntime installed
        onnx_path = os.path.join(self.artifacts_dir, "ecg_cnn.onnx")
        if os.path.exists(onnx_path):
            try:
                import onnxruntime as ort

                self._ecg_onnx_session = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
                logger.info("Loaded Layer 2 ECG 1D-CNN ONNX model from %s", onnx_path)
            except Exception as exc:
                logger.warning("Could not load ONNX ECG model (%s); falling back to sklearn rhythm model.", exc)

        ecg_rf_path = os.path.join(self.artifacts_dir, "ecg_rhythm_model.joblib")
        if os.path.exists(ecg_rf_path):
            self._ecg_rf_bundle = joblib.load(ecg_rf_path)
            logger.info("Loaded Layer 2 ECG rhythm baseline model from %s", ecg_rf_path)

    # -------------------------------------------------------------------------
    # Layer 1 — Personalized Early Deterioration Risk & Anomaly Predictor
    # -------------------------------------------------------------------------
    def predict_risk(
        self,
        telemetry_window: List[Dict[str, Any]],
        profile: Optional[Dict[str, Any]] = None,
        latest_measurement: Optional[Dict[str, Any]] = None,
        recent_alerts: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        vec, fmap = extract_risk_features(
            telemetry_window=telemetry_window,
            profile=profile,
            latest_measurement=latest_measurement,
            recent_alerts=recent_alerts,
        )

        if self._risk_bundle is not None:
            clf = self._risk_bundle["classifier"]
            iso = self._risk_bundle["anomaly_detector"]
            probs = clf.predict_proba(vec.reshape(1, -1))[0]
            classes = self._risk_bundle["class_labels"]

            prob_map = {cls: round(float(p), 4) for cls, p in zip(classes, probs)}
            best_idx = int(np.argmax(probs))
            predicted_condition = classes[best_idx]

            # Risk score = probability of ANY non-stable clinical pattern + anomaly boost
            non_stable_prob = 1.0 - float(prob_map.get("STABLE", 0.0))
            # IsolationForest decision_function: >0 normal, <0 anomalous
            raw_iso = float(iso.decision_function(vec.reshape(1, -1))[0])
            anomaly_score = round(max(0.0, min(1.0, 0.5 - raw_iso * 2.0)), 3)

            combined = min(1.0, non_stable_prob * 0.85 + anomaly_score * 0.15)
            risk_score = int(round(combined * 100))
            model_backend = self._risk_bundle.get("model_type", "sklearn")
            dataset_source = self._risk_bundle.get("dataset_source", "unknown")
        else:
            # Graceful deterministic fallback if model artifact hasn't been trained yet
            risk_score, predicted_condition, prob_map, anomaly_score = self._heuristic_risk_fallback(fmap)
            model_backend = "heuristic-fallback"
            dataset_source = "none"

        if risk_score >= 75:
            risk_level = "HIGH"
        elif risk_score >= 50:
            risk_level = "ELEVATED"
        elif risk_score >= 25:
            risk_level = "MODERATE"
        else:
            risk_level = "LOW"

        top_factors = self._explain_risk_factors(fmap, profile or {})

        return {
            "riskScore": risk_score,
            "riskLevel": risk_level,
            "predictedCondition": predicted_condition,
            "anomalyScore": anomaly_score,
            "probabilities": prob_map,
            "topFactors": top_factors,
            "features": fmap,
            "modelBackend": model_backend,
            "datasetSource": dataset_source,
        }

    @staticmethod
    def _heuristic_risk_fallback(fmap: Dict[str, float]):
        score = 8
        cond = "STABLE"
        if fmap["bpm_mean"] > 115 and fmap["spo2_mean"] < 93:
            score, cond = 92, "SHOCK_ANAPHYLAXIS_RISK"
        elif fmap["spo2_mean"] < 93:
            score, cond = 76, "RESPIRATORY_HYPOXIA_RISK"
        elif fmap["temp_body_c"] >= 37.8:
            score, cond = 68, "EARLY_FEBRILE_ONSET"
        elif fmap["is_resting"] > 0.5 and fmap["bpm_delta_from_resting"] > 25:
            score, cond = 58, "EARLY_STRESS_TACHYCARDIA"
        elif 0 < fmap["bpm_mean"] < 50:
            score, cond = 64, "BRADYCARDIA_RISK"
        probs = {c: (0.8 if c == cond else 0.04) for c in RISK_CLASS_LABELS}
        return score, cond, probs, round(score / 100.0, 3)

    @staticmethod
    def _explain_risk_factors(fmap: Dict[str, float], profile: Dict[str, Any]) -> List[str]:
        factors: List[str] = []
        delta_hr = fmap["bpm_delta_from_resting"]
        if fmap["is_resting"] > 0.5 and delta_hr >= 20:
            factors.append(f"Resting HR is +{delta_hr:.0f} BPM above personal resting baseline ({fmap['resting_hr']:.0f} BPM)")
        elif fmap["is_resting"] < 0.5 and fmap["bpm_mean"] >= 110:
            factors.append(f"Elevated HR ({fmap['bpm_mean']:.0f} BPM) contextualized with active movement ({fmap['activity_level']:.2f}g)")
        elif 0 < fmap["bpm_mean"] < 50:
            factors.append(f"Heart rate ({fmap['bpm_mean']:.0f} BPM) is below normal resting range")

        if fmap["spo2_mean"] < 94.0:
            factors.append(f"Oxygen saturation reduced ({fmap['spo2_mean']:.1f}%, min {fmap['spo2_min']:.1f}%)")
        if fmap["spo2_slope_per_min"] <= -0.5:
            factors.append(f"SpO2 trending downward ({fmap['spo2_slope_per_min']:.2f}%/min)")

        if fmap["temp_body_c"] >= 37.6:
            factors.append(f"Elevated body temperature ({fmap['temp_body_c']:.1f}°C)")
        elif fmap["temp_body_c"] <= 35.4:
            factors.append(f"Low body temperature ({fmap['temp_body_c']:.1f}°C)")

        if fmap["hrv_rmssd_ms"] > 0 and fmap["hrv_rmssd_ms"] < 22 and fmap["is_resting"] > 0.5:
            factors.append(f"Suppressed HRV ({fmap['hrv_rmssd_ms']:.0f} ms RMSSD) indicates autonomic stress")

        if fmap["allergy_count"] > 0 and (fmap["bpm_mean"] > 105 or fmap["spo2_mean"] < 94):
            allergies = ", ".join(profile.get("allergies") or [])
            factors.append(f"Documented allergy profile ({allergies}) increases anaphylaxis watch priority")

        if fmap["alerts_24h"] >= 1:
            factors.append(f"{int(fmap['alerts_24h'])} alert(s) recorded in the last 24h")
        if fmap["bmi"] >= 30.0:
            factors.append(f"Body profile context: BMI {fmap['bmi']:.1f} (elevated cardiometabolic load)")

        if not factors:
            factors.append("All vital trends are consistent with user's personal baseline")
        return factors[:5]

    # -------------------------------------------------------------------------
    # Layer 2 — Single-Lead ECG Rhythm Classifier (1D-CNN ONNX or RF Baseline)
    # -------------------------------------------------------------------------
    def classify_ecg(
        self,
        samples_mv: List[float],
        sample_rate_hz: int = 250,
        leads_off: bool = False,
    ) -> Dict[str, Any]:
        if leads_off:
            return {
                "rhythmClass": "LEADS_OFF",
                "confidence": 1.0,
                "signalQuality": 0.0,
                "probabilities": {},
                "metrics": {},
                "modelBackend": "hardware-lead-off",
            }

        if len(samples_mv) < sample_rate_hz * 2:
            return {
                "rhythmClass": "INSUFFICIENT_DATA",
                "confidence": 0.0,
                "signalQuality": 0.0,
                "probabilities": {},
                "metrics": {"sampleCount": len(samples_mv)},
                "modelBackend": "none",
            }

        feat_vec, fmap = extract_ecg_rhythm_features(samples_mv, sample_rate_hz=sample_rate_hz)

        # If signal quality is terrible (flatline or extreme noise), short-circuit safely
        if fmap["sqi_score"] < 0.12:
            return {
                "rhythmClass": "NOISY_ARTIFACT",
                "confidence": 0.92,
                "signalQuality": fmap["sqi_score"],
                "probabilities": {"NOISY_ARTIFACT": 0.92, "NORMAL_SINUS": 0.04, "AFIB_IRREGULAR": 0.02, "PVC_ECTOPIC": 0.02},
                "metrics": fmap,
                "modelBackend": "sqi-gate",
            }

        if self._ecg_onnx_session is not None:
            tensor = preprocess_ecg_for_cnn(samples_mv, sample_rate_hz=sample_rate_hz)
            input_name = self._ecg_onnx_session.get_inputs()[0].name
            logits = self._ecg_onnx_session.run(None, {input_name: tensor})[0][0]
            probs = _softmax(np.asarray(logits, dtype=np.float64))
            classes = ECG_RHYTHM_CLASSES
            model_backend = "onnx-1d-cnn"
        elif self._ecg_rf_bundle is not None:
            clf = self._ecg_rf_bundle["classifier"]
            probs = clf.predict_proba(feat_vec.reshape(1, -1))[0]
            classes = self._ecg_rf_bundle["class_labels"]
            model_backend = "sklearn-rhythm-baseline"
        else:
            probs = np.array([0.82, 0.08, 0.06, 0.04], dtype=np.float64)
            classes = ECG_RHYTHM_CLASSES
            model_backend = "heuristic-fallback"

        best_idx = int(np.argmax(probs))
        prob_map = {cls: round(float(p), 4) for cls, p in zip(classes, probs)}

        return {
            "rhythmClass": classes[best_idx],
            "confidence": round(float(probs[best_idx]), 3),
            "signalQuality": fmap["sqi_score"],
            "probabilities": prob_map,
            "metrics": fmap,
            "modelBackend": model_backend,
        }

    # -------------------------------------------------------------------------
    # Layer 3 — Clinical Context & Explanation (Amazon Bedrock + Fallback)
    # -------------------------------------------------------------------------
    def generate_clinical_insight(
        self,
        risk: Dict[str, Any],
        ecg: Dict[str, Any],
        profile: Optional[Dict[str, Any]] = None,
        latest_measurement: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if self.bedrock_enabled:
            bedrock_result = self._try_bedrock_summary(risk, ecg, profile or {}, latest_measurement or {})
            if bedrock_result is not None:
                return bedrock_result

        return self._deterministic_clinical_summary(risk, ecg, profile or {}, latest_measurement or {})

    def _try_bedrock_summary(
        self,
        risk: Dict[str, Any],
        ecg: Dict[str, Any],
        profile: Dict[str, Any],
        measurement: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        try:
            import boto3

            client = boto3.client("bedrock-runtime", region_name=self.aws_region)
            system_prompt = (
                "You are VitalGuard's clinical decision-support explainer. "
                "You NEVER diagnose diseases or prescribe medication. "
                "Given structured outputs from our ML risk model and ECG rhythm classifier plus patient body metrics "
                "and history, write a concise 2-3 sentence plain-English summary and 2-3 safe next-step recommendations "
                "as JSON with keys: headline (string), summary (string), recommendations (list of 2-3 short strings)."
            )
            context = {
                "risk": {
                    "score": risk["riskScore"],
                    "level": risk["riskLevel"],
                    "predictedCondition": risk["predictedCondition"],
                    "topFactors": risk["topFactors"],
                },
                "ecg": {
                    "rhythmClass": ecg["rhythmClass"],
                    "confidence": ecg["confidence"],
                    "signalQuality": ecg["signalQuality"],
                },
                "profile": {
                    "sex": profile.get("sex"),
                    "allergies": profile.get("allergies", []),
                    "conditions": profile.get("conditions", []),
                    "medications": profile.get("medications", []),
                },
                "bodyMetrics": {
                    "bmi": risk["features"].get("bmi"),
                    "whtr": risk["features"].get("whtr"),
                    "restingHr": measurement.get("restingHr"),
                },
            }
            resp = client.converse(
                modelId=self.bedrock_model_id,
                system=[{"text": system_prompt}],
                messages=[{"role": "user", "content": [{"text": json.dumps(context)}]}],
                inferenceConfig={"maxTokens": 260, "temperature": 0.2},
            )
            text = resp["output"]["message"]["content"][0]["text"].strip()
            # Extract JSON block if wrapped in markdown fences
            if "```" in text:
                text = text.split("```")[1].replace("json", "", 1).strip()
            parsed = json.loads(text)
            return {
                "headline": str(parsed.get("headline", f"{risk['riskLevel']} Risk Assessment")),
                "summary": str(parsed.get("summary", "")),
                "recommendations": list(parsed.get("recommendations", []))[:4],
                "provider": f"aws-bedrock:{self.bedrock_model_id}",
            }
        except Exception as exc:
            logger.warning("Amazon Bedrock invocation skipped (%s); using deterministic clinical explainer.", exc)
            return None

    @staticmethod
    def _deterministic_clinical_summary(
        risk: Dict[str, Any],
        ecg: Dict[str, Any],
        profile: Dict[str, Any],
        measurement: Dict[str, Any],
    ) -> Dict[str, Any]:
        cond = risk["predictedCondition"]
        level = risk["riskLevel"]
        score = risk["riskScore"]
        f = risk["features"]
        rhythm = ecg["rhythmClass"]
        rhythm_conf = int(round(ecg.get("confidence", 0.0) * 100))

        cond_titles = {
            "STABLE": "Vitals Stable & Within Personal Baseline",
            "EARLY_STRESS_TACHYCARDIA": "Elevated Resting Heart Rate Pattern Detected",
            "EARLY_FEBRILE_ONSET": "Early Febrile / Temperature Rise Pattern",
            "RESPIRATORY_HYPOXIA_RISK": "Reduced Oxygen Saturation Trend",
            "SHOCK_ANAPHYLAXIS_RISK": "High-Risk Acute Deterioration Pattern (Shock / Anaphylaxis Watch)",
            "BRADYCARDIA_RISK": "Lower-Than-Usual Heart Rate Pattern",
        }
        headline = cond_titles.get(cond, f"{level} Physiological Risk")

        rhythm_phrase = (
            f"Single-lead ECG suggests {rhythm.replace('_', ' ').title()} ({rhythm_conf}% confidence)."
            if rhythm not in ("INSUFFICIENT_DATA", "LEADS_OFF")
            else "ECG rhythm analysis requires attached electrodes and at least 2 seconds of clean signal."
        )

        allergies = profile.get("allergies") or []
        allergy_note = (
            f" Taking your documented allergies ({', '.join(allergies)}) into account."
            if allergies and cond in ("SHOCK_ANAPHYLAXIS_RISK", "RESPIRATORY_HYPOXIA_RISK")
            else ""
        )

        summary = (
            f"Composite early-risk score is {score}/100 ({level}). "
            f"Current mean HR is {f['bpm_mean']:.0f} BPM (resting baseline {f['resting_hr']:.0f} BPM), "
            f"SpO2 {f['spo2_mean']:.1f}%, and body temp {f['temp_body_c']:.1f}°C (BMI {f['bmi']:.1f}). "
            f"{rhythm_phrase}{allergy_note}"
        )

        recs: List[str] = []
        if cond == "SHOCK_ANAPHYLAXIS_RISK":
            recs.append("Check immediately for swelling, hives, dizziness, or breathing difficulty.")
            recs.append("Keep emergency medication (e.g., EpiPen if prescribed) ready and contact 112 if symptoms appear.")
        elif cond == "RESPIRATORY_HYPOXIA_RISK":
            recs.append("Sit upright, take slow deep breaths, and re-check MAX30100 finger contact.")
            recs.append("Seek prompt medical evaluation if SpO2 remains below 92%.")
        elif cond == "EARLY_FEBRILE_ONSET":
            recs.append("Verify temperature with a clinical thermometer and stay hydrated.")
            recs.append("Rest and monitor heart rate and temperature over the next 30 minutes.")
        elif cond == "EARLY_STRESS_TACHYCARDIA":
            recs.append("Sit down, rest quietly for 5 minutes, and re-capture a 10-second ECG strip.")
            recs.append("Export a PDF session summary if resting tachycardia persists.")
        elif cond == "BRADYCARDIA_RISK":
            recs.append("Check for lightheadedness or fatigue and verify sensor contact.")
            recs.append("Share an exported ECG strip with a clinician if unusually low HR persists.")
        else:
            recs.append("Continue routine monitoring; record periodic body measurements to keep your baseline accurate.")

        if rhythm in ("AFIB_IRREGULAR", "PVC_ECTOPIC"):
            recs.append(f"ECG classifier flagged {rhythm.replace('_', ' ')} — record a calm 10s strip and export PDF for medical review.")
        elif rhythm == "NOISY_ARTIFACT":
            recs.append("ECG signal is noisy — remain still for 10 seconds and check AD8232 pad adhesion.")

        return {
            "headline": headline,
            "summary": summary,
            "recommendations": recs[:3],
            "provider": "vitalguard-clinical-explainer",
        }

    # -------------------------------------------------------------------------
    # End-to-End 3-Layer Analysis Entrypoint
    # -------------------------------------------------------------------------
    def analyze(
        self,
        *,
        telemetry_window: List[Dict[str, Any]],
        ecg_samples_mv: List[float],
        ecg_sample_rate_hz: int = 250,
        leads_off: bool = False,
        profile: Optional[Dict[str, Any]] = None,
        latest_measurement: Optional[Dict[str, Any]] = None,
        recent_alerts: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        risk = self.predict_risk(
            telemetry_window=telemetry_window,
            profile=profile,
            latest_measurement=latest_measurement,
            recent_alerts=recent_alerts,
        )
        ecg = self.classify_ecg(
            samples_mv=ecg_samples_mv,
            sample_rate_hz=ecg_sample_rate_hz,
            leads_off=leads_off,
        )
        insight = self.generate_clinical_insight(
            risk=risk,
            ecg=ecg,
            profile=profile,
            latest_measurement=latest_measurement,
        )
        return {
            "analyzedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "risk": risk,
            "ecg": ecg,
            "insight": insight,
            "disclaimer": DISCLAIMER_TEXT,
        }
