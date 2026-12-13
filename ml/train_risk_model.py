"""Train Model 1: Personalized Early Deterioration Risk Classifier & Anomaly Detector.

Supports:
  1. Real clinical datasets extracted to CSV (VitalDB / MIMIC-IV / WESAD):
       python -m ml.train_risk_model --dataset path/to/vitals_dataset.csv
  2. Calibrated physiological bootstrap dataset (for immediate dev/testing before
     swapping in VitalDB/MIMIC):
       python -m ml.train_risk_model --synthetic-bootstrap

Outputs:
  - ml/artifacts/risk_model.joblib   (classifier + anomaly IsolationForest + metadata)
  - ml/artifacts/risk_metrics.json   (accuracy, macro F1, per-class report, confusion matrix)
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import time
from typing import List, Tuple

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import train_test_split

from ml.features import RISK_CLASS_LABELS, RISK_FEATURE_NAMES

ARTIFACTS_DIR = os.path.join(os.path.dirname(__file__), "artifacts")


def generate_synthetic_clinical_dataset(samples_per_class: int = 800, seed: int = 42) -> Tuple[np.ndarray, np.ndarray]:
    """Generates calibrated multi-class physiological trajectories for bootstrap training.

    Includes normal resting AND healthy vigorous exercise inside STABLE so the model
    learns to distinguish exercise tachycardia from resting deterioration.
    """
    rng = np.random.default_rng(seed)
    X_rows: List[List[float]] = []
    y_rows: List[int] = []

    def _base_profile() -> Tuple[float, float, float, float, float, float, float]:
        age = float(rng.uniform(18, 78))
        sex = float(rng.integers(0, 2))
        bmi = float(np.clip(rng.normal(24.5, 4.2), 16.5, 42.0))
        whtr = float(np.clip(0.40 + (bmi - 18.0) * 0.008 + rng.normal(0, 0.03), 0.36, 0.72))
        resting_hr = float(np.clip(rng.normal(66.0, 9.0), 48.0, 88.0))
        allergies = float(rng.choice([0, 0, 1, 2, 3], p=[0.45, 0.2, 0.18, 0.12, 0.05]))
        conditions = float(rng.choice([0, 1, 2], p=[0.6, 0.28, 0.12]))
        return age, sex, bmi, whtr, resting_hr, allergies, conditions

    for cls_idx, label in enumerate(RISK_CLASS_LABELS):
        n_cls = samples_per_class * 2 if label == "STABLE" else samples_per_class
        for i in range(n_cls):
            age, sex, bmi, whtr, rhr, allergies, conditions = _base_profile()
            max_hr = max(110.0, 220.0 - age)

            if label == "STABLE":
                # Mix 70% calm resting + 30% healthy exercise (high HR + high activity + good SpO2!)
                exercising = (i % 10) < 3
                if exercising:
                    bpm = float(rng.uniform(108, min(168, max_hr * 0.88)))
                    bpm_slope = float(rng.normal(1.2, 1.5))
                    spo2 = float(rng.uniform(95.5, 99.6))
                    spo2_min = spo2 - float(rng.uniform(0.2, 0.9))
                    spo2_slope = float(rng.normal(0.0, 0.15))
                    hrv = float(rng.uniform(18, 45))
                    temp = float(rng.uniform(36.7, 37.5))
                    temp_slope = float(rng.normal(0.02, 0.03))
                    act = float(rng.uniform(0.30, 0.85))
                    is_rest = 0.0
                    motion_art = float(rng.uniform(0.3, 0.9))
                else:
                    bpm = float(rhr + rng.normal(4.0, 6.5))
                    bpm_slope = float(rng.normal(0.0, 0.5))
                    spo2 = float(rng.uniform(96.0, 99.8))
                    spo2_min = spo2 - float(rng.uniform(0.1, 0.6))
                    spo2_slope = float(rng.normal(0.0, 0.08))
                    hrv = float(rng.uniform(30, 75))
                    temp = float(rng.uniform(36.1, 37.2))
                    temp_slope = float(rng.normal(0.0, 0.02))
                    act = float(rng.uniform(0.01, 0.14))
                    is_rest = 1.0
                    motion_art = float(rng.uniform(0.0, 0.1))
                alerts_24 = float(rng.choice([0, 0, 1], p=[0.8, 0.15, 0.05]))
                crit_7d = 0.0
                hrs_last = float(rng.uniform(24, 168))
                prior_anaph = 0.0
                prior_fall = 0.0

            elif label == "EARLY_STRESS_TACHYCARDIA":
                # Elevated HR while RESTING, suppressed HRV, normal SpO2 & normal temp
                bpm = float(max(rhr + rng.uniform(24, 58), rng.uniform(98, 145)))
                bpm_slope = float(rng.uniform(0.8, 6.5))
                spo2 = float(rng.uniform(94.5, 99.2))
                spo2_min = spo2 - float(rng.uniform(0.2, 1.0))
                spo2_slope = float(rng.normal(-0.05, 0.15))
                hrv = float(rng.uniform(10, 26))
                temp = float(rng.uniform(36.3, 37.4))
                temp_slope = float(rng.normal(0.01, 0.03))
                act = float(rng.uniform(0.01, 0.14))
                is_rest = 1.0
                motion_art = float(rng.uniform(0.0, 0.12))
                alerts_24 = float(rng.choice([0, 1, 2, 3], p=[0.4, 0.3, 0.2, 0.1]))
                crit_7d = float(rng.choice([0, 1], p=[0.7, 0.3]))
                hrs_last = float(rng.uniform(1, 72))
                prior_anaph = float(rng.choice([0, 1], p=[0.85, 0.15]))
                prior_fall = 0.0

            elif label == "EARLY_FEBRILE_ONSET":
                # Rising body temperature (>= 37.6..40.2 C) + compensatory HR increase
                temp = float(rng.uniform(37.6, 40.3))
                temp_slope = float(rng.uniform(0.03, 0.35))
                bpm = float(rhr + (temp - 36.6) * rng.uniform(9.0, 15.0) + rng.normal(0, 5))
                bpm_slope = float(rng.uniform(0.2, 3.0))
                spo2 = float(rng.uniform(94.0, 98.5))
                spo2_min = spo2 - float(rng.uniform(0.3, 1.2))
                spo2_slope = float(rng.normal(-0.05, 0.12))
                hrv = float(rng.uniform(14, 34))
                act = float(rng.uniform(0.01, 0.15))
                is_rest = 1.0
                motion_art = float(rng.uniform(0.0, 0.1))
                alerts_24 = float(rng.choice([0, 1, 2], p=[0.45, 0.35, 0.2]))
                crit_7d = float(rng.choice([0, 1], p=[0.75, 0.25]))
                hrs_last = float(rng.uniform(1, 96))
                prior_anaph = 0.0
                prior_fall = 0.0

            elif label == "RESPIRATORY_HYPOXIA_RISK":
                # Declining SpO2 (< 93.5%) without extreme tachycardia-shock combo
                spo2 = float(rng.uniform(83.0, 93.5))
                spo2_min = spo2 - float(rng.uniform(0.5, 2.5))
                spo2_slope = float(rng.uniform(-2.5, -0.15))
                bpm = float(rng.uniform(76, 118))
                bpm_slope = float(rng.uniform(0.0, 2.5))
                hrv = float(rng.uniform(14, 36))
                temp = float(rng.uniform(36.2, 37.7))
                temp_slope = float(rng.normal(0.0, 0.04))
                act = float(rng.uniform(0.01, 0.18))
                is_rest = 1.0
                motion_art = float(rng.uniform(0.0, 0.15))
                alerts_24 = float(rng.choice([0, 1, 2, 3], p=[0.35, 0.35, 0.2, 0.1]))
                crit_7d = float(rng.choice([0, 1, 2], p=[0.5, 0.35, 0.15]))
                hrs_last = float(rng.uniform(0.5, 48))
                prior_anaph = float(rng.choice([0, 1], p=[0.8, 0.2]))
                prior_fall = 0.0

            elif label == "SHOCK_ANAPHYLAXIS_RISK":
                # Combined tachycardia + falling SpO2 + low HRV (+ allergy/incident context)
                bpm = float(rng.uniform(116, 165))
                bpm_slope = float(rng.uniform(2.5, 14.0))
                spo2 = float(rng.uniform(82.0, 92.8))
                spo2_min = spo2 - float(rng.uniform(0.8, 3.0))
                spo2_slope = float(rng.uniform(-4.0, -0.5))
                hrv = float(rng.uniform(6, 20))
                temp = float(rng.uniform(35.1, 36.8))
                temp_slope = float(rng.uniform(-0.35, 0.02))
                act = float(rng.uniform(0.01, 0.16))
                is_rest = 1.0
                motion_art = float(rng.uniform(0.0, 0.2))
                allergies = float(rng.choice([1, 2, 3], p=[0.4, 0.4, 0.2]))
                alerts_24 = float(rng.choice([0, 1, 2, 4], p=[0.25, 0.35, 0.25, 0.15]))
                crit_7d = float(rng.choice([0, 1, 2], p=[0.35, 0.4, 0.25]))
                hrs_last = float(rng.uniform(0.1, 36))
                prior_anaph = float(rng.choice([0, 1, 2], p=[0.4, 0.4, 0.2]))
                prior_fall = float(rng.choice([0, 1], p=[0.75, 0.25]))

            else:  # BRADYCARDIA_RISK
                bpm = float(rng.uniform(32.0, 49.5))
                bpm_slope = float(rng.uniform(-4.0, 0.2))
                spo2 = float(rng.uniform(92.0, 98.0))
                spo2_min = spo2 - float(rng.uniform(0.2, 1.5))
                spo2_slope = float(rng.normal(-0.1, 0.15))
                hrv = float(rng.uniform(25, 95))
                temp = float(rng.uniform(34.8, 36.6))
                temp_slope = float(rng.uniform(-0.15, 0.02))
                act = float(rng.uniform(0.01, 0.10))
                is_rest = 1.0
                motion_art = float(rng.uniform(0.0, 0.08))
                alerts_24 = float(rng.choice([0, 1, 2], p=[0.5, 0.35, 0.15]))
                crit_7d = float(rng.choice([0, 1], p=[0.7, 0.3]))
                hrs_last = float(rng.uniform(1, 72))
                prior_anaph = 0.0
                prior_fall = float(rng.choice([0, 1], p=[0.75, 0.25]))

            row = [
                bpm,
                bpm_slope,
                bpm - rhr,
                bpm / max_hr,
                spo2,
                spo2_min,
                spo2_slope,
                hrv,
                temp,
                temp_slope,
                act,
                is_rest,
                motion_art,
                age,
                sex,
                bmi,
                whtr,
                rhr,
                allergies,
                conditions,
                alerts_24,
                crit_7d,
                hrs_last,
                prior_anaph,
                prior_fall,
            ]
            X_rows.append(row)
            y_rows.append(cls_idx)

    return np.asarray(X_rows, dtype=np.float32), np.asarray(y_rows, dtype=np.int64)


def load_csv_dataset(csv_path: str) -> Tuple[np.ndarray, np.ndarray]:
    X_rows: List[List[float]] = []
    y_rows: List[int] = []
    label_to_idx = {name: i for i, name in enumerate(RISK_CLASS_LABELS)}
    with open(csv_path, "r", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            raw_label = row["label"].strip()
            cls_idx = int(raw_label) if raw_label.isdigit() else label_to_idx[raw_label]
            X_rows.append([float(row[f]) for f in RISK_FEATURE_NAMES])
            y_rows.append(cls_idx)
    return np.asarray(X_rows, dtype=np.float32), np.asarray(y_rows, dtype=np.int64)


def train_and_save(
    X: np.ndarray,
    y: np.ndarray,
    dataset_source: str,
    out_dir: str = ARTIFACTS_DIR,
) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    clf = HistGradientBoostingClassifier(
        max_iter=160,
        max_depth=6,
        learning_rate=0.07,
        l2_regularization=1.0,
        random_state=42,
    )
    clf.fit(X_train, y_train)

    # Fit IsolationForest strictly on STABLE (class 0) population to score novel anomalies
    X_stable = X_train[y_train == 0]
    anomaly_detector = IsolationForest(
        n_estimators=120,
        contamination=0.03,
        random_state=42,
    )
    anomaly_detector.fit(X_stable)

    y_pred = clf.predict(X_test)
    acc = float(accuracy_score(y_test, y_pred))
    macro_f1 = float(f1_score(y_test, y_pred, average="macro"))
    cm = confusion_matrix(y_test, y_pred).tolist()
    report = classification_report(
        y_test, y_pred, target_names=RISK_CLASS_LABELS, output_dict=True, zero_division=0
    )

    bundle = {
        "model_type": "HistGradientBoostingClassifier+IsolationForest",
        "feature_names": RISK_FEATURE_NAMES,
        "class_labels": RISK_CLASS_LABELS,
        "dataset_source": dataset_source,
        "trained_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "classifier": clf,
        "anomaly_detector": anomaly_detector,
        "metrics": {"accuracy": round(acc, 4), "macro_f1": round(macro_f1, 4)},
    }

    model_path = os.path.join(out_dir, "risk_model.joblib")
    metrics_path = os.path.join(out_dir, "risk_metrics.json")
    joblib.dump(bundle, model_path, compress=3)

    metrics_payload = {
        "model": bundle["model_type"],
        "dataset_source": dataset_source,
        "trained_at": bundle["trained_at"],
        "train_samples": int(len(X_train)),
        "test_samples": int(len(X_test)),
        "accuracy": round(acc, 4),
        "macro_f1": round(macro_f1, 4),
        "classes": RISK_CLASS_LABELS,
        "confusion_matrix": cm,
        "classification_report": report,
    }
    with open(metrics_path, "w", encoding="utf-8") as fh:
        json.dump(metrics_payload, fh, indent=2)

    print(f"[Risk Model] Saved {model_path} ({os.path.getsize(model_path) / 1024:.1f} KB)")
    print(f"[Risk Model] Accuracy={acc:.4f} | Macro-F1={macro_f1:.4f}")
    return metrics_payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Train VitalGuard Early Deterioration Risk Model")
    parser.add_argument("--dataset", default=None, help="Path to clinical CSV (VitalDB / MIMIC / WESAD)")
    parser.add_argument("--synthetic-bootstrap", action="store_true", help="Train on calibrated physiological bootstrap data")
    parser.add_argument("--samples-per-class", type=int, default=800)
    args = parser.parse_args()

    if args.dataset:
        X, y = load_csv_dataset(args.dataset)
        src = f"csv:{os.path.basename(args.dataset)}"
    else:
        X, y = generate_synthetic_clinical_dataset(samples_per_class=args.samples_per_class)
        src = "synthetic-physiological-bootstrap"

    train_and_save(X, y, dataset_source=src)


if __name__ == "__main__":
    main()
