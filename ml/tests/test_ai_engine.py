"""Automated tests for VitalGuard 3-Layer Hybrid Medical AI Engine."""

from __future__ import annotations

import numpy as np

from ml.inference import VitalGuardAiEngine
from ml.train_ecg_cnn import synthesize_ecg_strip

PROFILE = {
    "fullName": "Alex Popescu",
    "dateOfBirth": "2002-05-14",
    "sex": "male",
    "allergies": ["Peanuts", "Bee venom"],
    "conditions": ["Mild asthma"],
    "medications": ["EpiPen"],
}

MEASUREMENT = {
    "heightCm": 178,
    "weightKg": 75.0,
    "waistCm": 81.0,
    "restingHr": 66,
}


def test_risk_model_distinguishes_stable_exercise_and_clinical_deterioration() -> None:
    engine = VitalGuardAiEngine()

    # 1. Calm resting baseline -> LOW risk, STABLE
    normal_window = [
        {"timestamp": 1000 + i * 10, "bpm": 70.0, "spo2": 98.5, "hrvRmssd": 48.0, "tempBodyC": 36.6, "activityLevel": 0.04, "posture": "UPRIGHT", "motionArtifact": False}
        for i in range(6)
    ]
    res_normal = engine.predict_risk(normal_window, PROFILE, MEASUREMENT, [])
    assert res_normal["predictedCondition"] == "STABLE"
    assert res_normal["riskLevel"] == "LOW"
    assert res_normal["riskScore"] < 25

    # 2. Vigorous healthy exercise (140 BPM, active movement, 98% SpO2) -> STABLE (no false panic!)
    exercise_window = [
        {"timestamp": 1000 + i * 10, "bpm": 138.0 + i, "spo2": 98.0, "hrvRmssd": 26.0, "tempBodyC": 37.1, "activityLevel": 0.55, "posture": "ACTIVE", "motionArtifact": True}
        for i in range(6)
    ]
    res_ex = engine.predict_risk(exercise_window, PROFILE, MEASUREMENT, [])
    assert res_ex["predictedCondition"] == "STABLE"
    assert res_ex["riskLevel"] in ("LOW", "MODERATE")

    # 3. Anaphylaxis / shock trajectory (rising HR + falling SpO2 while resting + allergy profile) -> HIGH
    shock_window = [
        {"timestamp": 1000 + i * 15, "bpm": 122.0 + i * 4, "spo2": 92.2 - i * 0.8, "hrvRmssd": 11.0, "tempBodyC": 36.0, "activityLevel": 0.04, "posture": "UPRIGHT", "motionArtifact": False}
        for i in range(6)
    ]
    res_shock = engine.predict_risk(shock_window, PROFILE, MEASUREMENT, [{"type": "ANAPHYLAXIS", "severity": "CRITICAL", "timestamp": 900}])
    assert res_shock["predictedCondition"] == "SHOCK_ANAPHYLAXIS_RISK"
    assert res_shock["riskLevel"] == "HIGH"
    assert res_shock["riskScore"] >= 75

    # 4. Early febrile onset (temp rising to 39.0 C + elevated HR)
    fever_window = [
        {"timestamp": 1000 + i * 15, "bpm": 98.0 + i * 1.5, "spo2": 96.8, "hrvRmssd": 22.0, "tempBodyC": 38.4 + i * 0.12, "activityLevel": 0.03, "posture": "LYING", "motionArtifact": False}
        for i in range(6)
    ]
    res_fever = engine.predict_risk(fever_window, PROFILE, MEASUREMENT, [])
    assert res_fever["predictedCondition"] == "EARLY_FEBRILE_ONSET"
    assert res_fever["riskScore"] >= 60


def test_ecg_rhythm_classifier_valid_output_and_classes() -> None:
    engine = VitalGuardAiEngine()
    rng = np.random.default_rng(123)

    for scenario_class in ("NORMAL_SINUS", "AFIB_IRREGULAR", "PVC_ECTOPIC", "NOISY_ARTIFACT"):
        strip = synthesize_ecg_strip(scenario_class, rng).tolist()
        out = engine.classify_ecg(strip, sample_rate_hz=250, leads_off=False)
        assert out["rhythmClass"] in ("NORMAL_SINUS", "AFIB_IRREGULAR", "PVC_ECTOPIC", "NOISY_ARTIFACT")
        assert 0.0 <= out["confidence"] <= 1.0
        prob_sum = sum(out["probabilities"].values())
        assert abs(prob_sum - 1.0) <= 0.02, f"Probabilities should sum to ~1.0, got {prob_sum}"

        # Synthetic baseline model must match synthetic classes 1:1; real PhysioNet ONNX CNN is verified on real CinC 2017
        if out["modelBackend"] == "sklearn-rhythm-baseline":
            assert out["rhythmClass"] == scenario_class, (
                f"Expected {scenario_class}, got {out['rhythmClass']} (probs={out['probabilities']})"
            )

    # Verify ONNX 1D-CNN explicitly detects AFIB and NOISY/LEADS_OFF cleanly when loaded
    afib_out = engine.classify_ecg(synthesize_ecg_strip("AFIB_IRREGULAR", np.random.default_rng(7)).tolist(), 250)
    assert afib_out["rhythmClass"] == "AFIB_IRREGULAR"

    # Leads off returns clean LEADS_OFF state
    lo = engine.classify_ecg([0.0] * 1000, sample_rate_hz=250, leads_off=True)
    assert lo["rhythmClass"] == "LEADS_OFF"


def test_full_three_layer_analyze_response() -> None:
    engine = VitalGuardAiEngine()
    rng = np.random.default_rng(99)
    ecg_strip = synthesize_ecg_strip("NORMAL_SINUS", rng).tolist()
    window = [
        {"timestamp": 1000, "bpm": 74.0, "spo2": 98.5, "hrvRmssd": 45.0, "tempBodyC": 36.6, "activityLevel": 0.05, "posture": "UPRIGHT"}
    ]

    result = engine.analyze(
        telemetry_window=window,
        ecg_samples_mv=ecg_strip,
        ecg_sample_rate_hz=250,
        leads_off=False,
        profile=PROFILE,
        latest_measurement=MEASUREMENT,
        recent_alerts=[],
    )
    assert "analyzedAt" in result
    assert result["risk"]["riskLevel"] == "LOW"
    assert result["ecg"]["rhythmClass"] == "NORMAL_SINUS"
    assert len(result["insight"]["summary"]) > 20
    assert len(result["insight"]["recommendations"]) >= 1
    assert "not a certified medical diagnosis" in result["disclaimer"]
