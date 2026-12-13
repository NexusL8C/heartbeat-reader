"""Train Model 2: Single-Lead ECG Rhythm Classifier (1D-CNN ONNX + sklearn baseline).

Classes (aligned with PhysioNet/CinC Challenge 2017 single-lead ECG):
  0: NORMAL_SINUS     - Regular PQRST sinus rhythm
  1: AFIB_IRREGULAR   - Absent P-waves + irregularly irregular RR intervals + fibrillatory f-waves
  2: PVC_ECTOPIC      - Occasional premature wide bizarre QRS complexes + compensatory pause
  3: NOISY_ARTIFACT   - Excessive motion/EMG noise, 50 Hz interference, or electrode pop

Usage:
  # Fast local CPU baseline (RandomForest on 13 rhythm/SQI features, zero GPU needed):
  python -m ml.train_ecg_cnn --backend sklearn --synthetic-bootstrap

  # Deep Residual 1D-CNN in PyTorch + ONNX export (recommended on Google Colab GPU):
  python -m ml.train_ecg_cnn --backend pytorch --synthetic-bootstrap --epochs 15

  # Real PhysioNet/CinC 2017 dataset folder (containing REFERENCE.csv + A*.mat files):
  python -m ml.train_ecg_cnn --backend pytorch --cinc2017-dir ./data/cinc2017 --epochs 25
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import time
from typing import List, Tuple

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import train_test_split

from ml.features import (
    ECG_FEATURE_NAMES,
    ECG_RHYTHM_CLASSES,
    extract_ecg_rhythm_features,
    preprocess_ecg_for_cnn,
)

ARTIFACTS_DIR = os.path.join(os.path.dirname(__file__), "artifacts")
SAMPLE_RATE_HZ = 250
WINDOW_SECONDS = 10
TARGET_LEN = SAMPLE_RATE_HZ * WINDOW_SECONDS  # 2500 samples


def _gaussian(t: np.ndarray, mu: float, amp: float, sigma: float) -> np.ndarray:
    return amp * np.exp(-0.5 * ((t - mu) / sigma) ** 2)


def synthesize_ecg_strip(rhythm_class: str, rng: np.random.Generator) -> np.ndarray:
    """Synthesizes a 10-second 250 Hz single-lead ECG strip for one of the 4 rhythm classes."""
    t = np.arange(TARGET_LEN, dtype=np.float64) / float(SAMPLE_RATE_HZ)
    sig = np.zeros(TARGET_LEN, dtype=np.float64)

    if rhythm_class == "NOISY_ARTIFACT":
        # Severe EMG noise, electrode motion spikes & 50 Hz mains interference
        sig = rng.normal(0.0, 0.55, size=TARGET_LEN)
        sig += 0.50 * np.sin(2.0 * math.pi * 50.0 * t + rng.uniform(0, 6.28))
        sig += 0.45 * np.sin(2.0 * math.pi * rng.uniform(0.3, 1.2) * t)
        for _ in range(int(rng.integers(2, 6))):
            idx = int(rng.integers(20, TARGET_LEN - 20))
            sig[idx : idx + 12] += rng.uniform(-3.0, 3.0)
        return sig.astype(np.float32)

    # Generate beat centers across 10 seconds
    cursor = float(rng.uniform(0.15, 0.55))
    beat_idx = 0
    base_hr = float(rng.uniform(56, 105)) if rhythm_class != "AFIB_IRREGULAR" else float(rng.uniform(75, 138))
    base_rr = 60.0 / base_hr

    while cursor < WINDOW_SECONDS - 0.15:
        if rhythm_class == "NORMAL_SINUS":
            rr = base_rr * (1.0 + 0.035 * math.sin(2.0 * math.pi * 0.22 * cursor) + float(rng.normal(0, 0.018)))
            # Clean P-Q-R-S-T morphology
            sig += _gaussian(t, cursor - 0.16, rng.uniform(0.11, 0.18), 0.022)   # P
            sig += _gaussian(t, cursor - 0.03, -0.11, 0.008)                     # Q
            sig += _gaussian(t, cursor, rng.uniform(1.15, 1.55), 0.011)          # R
            sig += _gaussian(t, cursor + 0.03, -0.26, 0.011)                     # S
            sig += _gaussian(t, cursor + 0.24, rng.uniform(0.22, 0.36), 0.042)   # T
            cursor += max(0.35, rr)

        elif rhythm_class == "AFIB_IRREGULAR":
            # Irregularly irregular RR intervals + NO P-wave + fine fibrillatory baseline waves
            rr = float(rng.uniform(0.34, 1.18))
            sig += _gaussian(t, cursor - 0.025, -0.09, 0.008)
            sig += _gaussian(t, cursor, rng.uniform(1.0, 1.45), 0.011)
            sig += _gaussian(t, cursor + 0.028, -0.22, 0.011)
            sig += _gaussian(t, cursor + 0.22, rng.uniform(0.15, 0.28), 0.042)
            cursor += rr

        elif rhythm_class == "PVC_ECTOPIC":
            # Every 3rd or 4th beat is an early wide bizarre ventricular beat + compensatory pause
            is_pvc = (beat_idx % int(rng.choice([3, 4]))) == 2
            if is_pvc:
                # Wide QRS (~140 ms), tall bizarre amplitude, inverted T wave, no P wave
                sig += _gaussian(t, cursor, rng.uniform(1.65, 2.35), 0.034)
                sig += _gaussian(t, cursor + 0.075, -0.75, 0.030)
                sig += _gaussian(t, cursor + 0.22, -0.35, 0.050)
                cursor += base_rr * float(rng.uniform(1.30, 1.50))  # Compensatory pause
            else:
                sig += _gaussian(t, cursor - 0.16, 0.14, 0.022)
                sig += _gaussian(t, cursor - 0.03, -0.10, 0.008)
                sig += _gaussian(t, cursor, rng.uniform(1.1, 1.35), 0.011)
                sig += _gaussian(t, cursor + 0.03, -0.24, 0.011)
                sig += _gaussian(t, cursor + 0.24, 0.28, 0.040)
                next_is_pvc = ((beat_idx + 1) % 3) == 2
                cursor += base_rr * (float(rng.uniform(0.58, 0.72)) if next_is_pvc else float(rng.uniform(0.96, 1.04)))
        beat_idx += 1

    # Add realistic AFib fibrillatory f-waves (4-8 Hz low amplitude)
    if rhythm_class == "AFIB_IRREGULAR":
        sig += 0.05 * np.sin(2.0 * math.pi * rng.uniform(4.5, 7.5) * t + rng.uniform(0, 6.28))
        sig += 0.035 * np.sin(2.0 * math.pi * rng.uniform(5.5, 8.5) * t + rng.uniform(0, 6.28))

    # Realistic wearable baseline wander + slight sensor noise
    sig += rng.uniform(0.02, 0.09) * np.sin(2.0 * math.pi * rng.uniform(0.15, 0.35) * t)
    sig += rng.normal(0.0, rng.uniform(0.015, 0.045), size=TARGET_LEN)
    return sig.astype(np.float32)


def build_synthetic_ecg_dataset(samples_per_class: int = 250, seed: int = 42) -> Tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    waves: List[np.ndarray] = []
    labels: List[int] = []
    for cls_idx, cls_name in enumerate(ECG_RHYTHM_CLASSES):
        for _ in range(samples_per_class):
            waves.append(synthesize_ecg_strip(cls_name, rng))
            labels.append(cls_idx)
    return np.asarray(waves, dtype=np.float32), np.asarray(labels, dtype=np.int64)


def load_cinc2017_dataset(data_dir: str) -> Tuple[np.ndarray, np.ndarray]:
    """Loads official PhysioNet/CinC Challenge 2017 single-lead ECG dataset (.mat + REFERENCE.csv)."""
    from scipy.io import loadmat

    ref_path = os.path.join(data_dir, "REFERENCE.csv")
    if not os.path.exists(ref_path):
        raise FileNotFoundError(f"REFERENCE.csv not found in {data_dir}")

    # Map CinC labels: N -> NORMAL_SINUS (0), A -> AFIB_IRREGULAR (1), O -> PVC_ECTOPIC (2), ~ -> NOISY_ARTIFACT (3)
    cinc_map = {"N": 0, "A": 1, "O": 2, "~": 3}
    waves: List[np.ndarray] = []
    labels: List[int] = []

    with open(ref_path, "r", encoding="utf-8") as fh:
        for row in csv.reader(fh):
            if len(row) < 2 or row[1].strip() not in cinc_map:
                continue
            rec_id = row[0].strip()
            mat_path = os.path.join(data_dir, f"{rec_id}.mat")
            if not os.path.exists(mat_path):
                continue
            raw = loadmat(mat_path)["val"][0].astype(np.float32)
            # CinC 2017 is sampled at 300 Hz -> preprocess_ecg_for_cnn resamples to 250 Hz & 2500 samples
            pre = preprocess_ecg_for_cnn(raw.tolist(), sample_rate_hz=300, target_rate_hz=SAMPLE_RATE_HZ, target_length=TARGET_LEN)
            waves.append(pre[0, 0])
            labels.append(cinc_map[row[1].strip()])

    return np.asarray(waves, dtype=np.float32), np.asarray(labels, dtype=np.int64)


def train_sklearn_baseline(waves: np.ndarray, labels: np.ndarray, dataset_source: str, out_dir: str = ARTIFACTS_DIR) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    feat_rows = [extract_ecg_rhythm_features(w.tolist(), sample_rate_hz=SAMPLE_RATE_HZ)[0] for w in waves]
    X = np.asarray(feat_rows, dtype=np.float32)
    y = labels

    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)
    clf = RandomForestClassifier(
        n_estimators=180,
        max_depth=12,
        min_samples_leaf=2,
        random_state=42,
        n_jobs=-1,
    )
    clf.fit(X_train, y_train)
    y_pred = clf.predict(X_test)

    acc = float(accuracy_score(y_test, y_pred))
    macro_f1 = float(f1_score(y_test, y_pred, average="macro"))
    cm = confusion_matrix(y_test, y_pred).tolist()
    report = classification_report(y_test, y_pred, target_names=ECG_RHYTHM_CLASSES, output_dict=True, zero_division=0)

    bundle = {
        "model_type": "RandomForestEcgRhythmBaseline",
        "feature_names": ECG_FEATURE_NAMES,
        "class_labels": ECG_RHYTHM_CLASSES,
        "sample_rate_hz": SAMPLE_RATE_HZ,
        "dataset_source": dataset_source,
        "trained_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "classifier": clf,
        "metrics": {"accuracy": round(acc, 4), "macro_f1": round(macro_f1, 4)},
    }

    model_path = os.path.join(out_dir, "ecg_rhythm_model.joblib")
    metrics_path = os.path.join(out_dir, "ecg_metrics.json")
    joblib.dump(bundle, model_path, compress=3)

    metrics = {
        "model": bundle["model_type"],
        "dataset_source": dataset_source,
        "trained_at": bundle["trained_at"],
        "train_samples": int(len(X_train)),
        "test_samples": int(len(X_test)),
        "accuracy": round(acc, 4),
        "macro_f1": round(macro_f1, 4),
        "classes": ECG_RHYTHM_CLASSES,
        "confusion_matrix": cm,
        "classification_report": report,
    }
    with open(metrics_path, "w", encoding="utf-8") as fh:
        json.dump(metrics, fh, indent=2)

    print(f"[ECG Baseline] Saved {model_path} ({os.path.getsize(model_path) / 1024:.1f} KB)")
    print(f"[ECG Baseline] Accuracy={acc:.4f} | Macro-F1={macro_f1:.4f}")
    return metrics


def train_pytorch_1d_cnn(
    waves: np.ndarray,
    labels: np.ndarray,
    dataset_source: str,
    epochs: int = 15,
    batch_size: int = 32,
    out_dir: str = ARTIFACTS_DIR,
) -> dict:
    """Trains compact Residual 1D-CNN (~115K params) in PyTorch & exports ecg_cnn.onnx."""
    import torch
    import torch.nn as nn
    from torch.utils.data import DataLoader, TensorDataset

    class ResBlock1D(nn.Module):
        def __init__(self, in_ch: int, out_ch: int, stride: int = 2) -> None:
            super().__init__()
            self.conv1 = nn.Conv1d(in_ch, out_ch, kernel_size=7, stride=stride, padding=3, bias=False)
            self.bn1 = nn.BatchNorm1d(out_ch)
            self.relu = nn.ReLU(inplace=True)
            self.conv2 = nn.Conv1d(out_ch, out_ch, kernel_size=5, stride=1, padding=2, bias=False)
            self.bn2 = nn.BatchNorm1d(out_ch)
            self.shortcut = (
                nn.Sequential(nn.Conv1d(in_ch, out_ch, kernel_size=1, stride=stride, bias=False), nn.BatchNorm1d(out_ch))
                if (stride != 1 or in_ch != out_ch)
                else nn.Identity()
            )

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            out = self.relu(self.bn1(self.conv1(x)))
            out = self.bn2(self.conv2(out))
            return self.relu(out + self.shortcut(x))

    class VitalGuardEcgNet(nn.Module):
        def __init__(self, num_classes: int = 4) -> None:
            super().__init__()
            self.stem = nn.Sequential(
                nn.Conv1d(1, 24, kernel_size=11, stride=2, padding=5, bias=False),
                nn.BatchNorm1d(24),
                nn.ReLU(inplace=True),
            )
            self.layer1 = ResBlock1D(24, 32, stride=2)
            self.layer2 = ResBlock1D(32, 64, stride=2)
            self.layer3 = ResBlock1D(64, 96, stride=2)
            self.layer4 = ResBlock1D(96, 128, stride=2)
            self.pool = nn.AdaptiveAvgPool1d(1)
            self.dropout = nn.Dropout(0.3)
            self.fc = nn.Linear(128, num_classes)

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            x = self.stem(x)
            x = self.layer1(x)
            x = self.layer2(x)
            x = self.layer3(x)
            x = self.layer4(x)
            x = self.pool(x).squeeze(-1)
            return self.fc(self.dropout(x))

    os.makedirs(out_dir, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    # Normalize every waveform identically to live inference
    X_norm = np.concatenate(
        [preprocess_ecg_for_cnn(w.tolist(), SAMPLE_RATE_HZ, SAMPLE_RATE_HZ, TARGET_LEN) for w in waves],
        axis=0,
    )
    X_train, X_test, y_train, y_test = train_test_split(X_norm, labels, test_size=0.2, random_state=42, stratify=labels)

    train_loader = DataLoader(
        TensorDataset(torch.from_numpy(X_train), torch.from_numpy(y_train)),
        batch_size=batch_size,
        shuffle=True,
    )
    test_loader = DataLoader(
        TensorDataset(torch.from_numpy(X_test), torch.from_numpy(y_test)),
        batch_size=batch_size,
        shuffle=False,
    )

    model = VitalGuardEcgNet(num_classes=len(ECG_RHYTHM_CLASSES)).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1.5e-3, weight_decay=1e-4)
    criterion = nn.CrossEntropyLoss()

    for epoch in range(1, epochs + 1):
        model.train()
        total_loss = 0.0
        for bx, by in train_loader:
            bx, by = bx.to(device), by.to(device)
            optimizer.zero_grad()
            loss = criterion(model(bx), by)
            loss.backward()
            optimizer.step()
            total_loss += float(loss.item()) * len(bx)
        print(f"Epoch {epoch:02d}/{epochs} | train_loss={total_loss / len(X_train):.4f}")

    model.eval()
    preds: List[int] = []
    with torch.no_grad():
        for bx, _ in test_loader:
            logits = model(bx.to(device))
            preds.extend(logits.argmax(dim=1).cpu().tolist())

    acc = float(accuracy_score(y_test, preds))
    macro_f1 = float(f1_score(y_test, preds, average="macro"))
    cm = confusion_matrix(y_test, preds).tolist()
    report = classification_report(y_test, preds, target_names=ECG_RHYTHM_CLASSES, output_dict=True, zero_division=0)

    # Export to ONNX for fast serverless AWS Lambda inference (zero PyTorch dependency at runtime!)
    onnx_path = os.path.join(out_dir, "ecg_cnn.onnx")
    dummy_input = torch.randn(1, 1, TARGET_LEN, device="cpu")
    model_cpu = model.to("cpu").eval()
    torch.onnx.export(
        model_cpu,
        dummy_input,
        onnx_path,
        input_names=["ecg_signal"],
        output_names=["logits"],
        dynamic_axes={"ecg_signal": {0: "batch"}, "logits": {0: "batch"}},
        opset_version=17,
    )

    metrics = {
        "model": "VitalGuardEcgNet-1D-CNN (ONNX)",
        "dataset_source": dataset_source,
        "trained_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "train_samples": int(len(X_train)),
        "test_samples": int(len(X_test)),
        "accuracy": round(acc, 4),
        "macro_f1": round(macro_f1, 4),
        "classes": ECG_RHYTHM_CLASSES,
        "confusion_matrix": cm,
        "classification_report": report,
    }
    with open(os.path.join(out_dir, "ecg_cnn_metrics.json"), "w", encoding="utf-8") as fh:
        json.dump(metrics, fh, indent=2)

    print(f"[ECG 1D-CNN] Exported ONNX model to {onnx_path} ({os.path.getsize(onnx_path) / 1024:.1f} KB)")
    print(f"[ECG 1D-CNN] Accuracy={acc:.4f} | Macro-F1={macro_f1:.4f}")
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Train VitalGuard Single-Lead ECG Rhythm Classifier")
    parser.add_argument("--backend", choices=["sklearn", "pytorch"], default="sklearn")
    parser.add_argument("--cinc2017-dir", default=None, help="Path to PhysioNet/CinC 2017 dataset directory")
    parser.add_argument("--synthetic-bootstrap", action="store_true")
    parser.add_argument("--samples-per-class", type=int, default=260)
    parser.add_argument("--epochs", type=int, default=15)
    args = parser.parse_args()

    if args.cinc2017_dir:
        waves, labels = load_cinc2017_dataset(args.cinc2017_dir)
        src = f"physionet-cinc2017:{os.path.basename(args.cinc2017_dir)}"
    else:
        waves, labels = build_synthetic_ecg_dataset(samples_per_class=args.samples_per_class)
        src = "synthetic-4class-ecg-bootstrap"

    if args.backend == "pytorch":
        train_pytorch_1d_cnn(waves, labels, dataset_source=src, epochs=args.epochs)
    else:
        train_sklearn_baseline(waves, labels, dataset_source=src)


if __name__ == "__main__":
    main()
