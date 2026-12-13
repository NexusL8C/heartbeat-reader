# VitalGuard 3-Layer Hybrid Medical AI (`ml/`)

This package implements the cloud-hosted **Option C** AI architecture designed to augment (never replace) the deterministic safety guardrails running on the Raspberry Pi Zero 2 W.

## The 3 AI Layers

1. **Layer 1 — Early Deterioration Risk & Personalized Anomaly Predictor (`train_risk_model.py`)**
   - Uses `HistGradientBoostingClassifier` + `IsolationForest` over **25 clinical features** combining live/rolling vital trends (`BPM`, `SpO2`, `HRV`, `Body Temp`, slopes, `MPU-6500` posture/activity), **body measurements** (`Age`, `Sex`, `BMI`, `WHtR`, `Resting HR`), documented allergies/conditions, and **prior incident history** (24h/7d alerts).
   - Explicitly trained to distinguish healthy exercise (`ACTIVE` posture + good SpO2) from resting physiological deterioration.

2. **Layer 2 — Single-Lead ECG Rhythm Classifier (`train_ecg_cnn.py`)**
   - Classifies 10-second `AD8232 + ADS1115` 250 Hz ECG windows into 4 classes: `NORMAL_SINUS`, `AFIB_IRREGULAR`, `PVC_ECTOPIC`, and `NOISY_ARTIFACT`.
   - Includes both a **PyTorch Residual 1D-CNN → ONNX exporter** (`ecg_cnn.onnx`, ~115K parameters, ready for Google Colab GPU + real PhysioNet/CinC 2017 data) and a fast **RandomForest rhythm baseline** (`ecg_rhythm_model.joblib`) using 13 interpretable RR/HRV/QRS/SQI features.
   - `ml/inference.py` automatically uses `ecg_cnn.onnx` whenever present and `onnxruntime` is installed, falling back transparently to `ecg_rhythm_model.joblib`.

3. **Layer 3 — Clinical Context & Explanation Layer (`inference.py`)**
   - Synthesizes Layer 1 + Layer 2 structured outputs with the patient's body profile, allergies, and prior incidents into a concise plain-English summary and safe recommendations.
   - Supports **Amazon Bedrock** (`BEDROCK_ENABLED=true`, default `eu.amazon.nova-lite-v1:0` in `eu-central-1` Frankfurt) with a deterministic clinical explainer fallback offline/locally.

---

## Training Commands

### 1. Train Bootstrap Models Locally (CPU, ~5 seconds)
```powershell
.\.venv\Scripts\python.exe -m ml.train_risk_model --synthetic-bootstrap
.\.venv\Scripts\python.exe -m ml.train_ecg_cnn --backend sklearn --synthetic-bootstrap
```

### 2. Train Deep 1D-CNN on Real PhysioNet/CinC 2017 Data (Google Colab GPU)
- **Fastest (Turnkey Colab Notebook):** Upload **`ml/VitalGuard_ECG_1DCNN_Colab.ipynb`** to Google Colab (**File → Upload notebook**), select **Runtime → Change runtime type → T4 GPU**, and click **Runtime → Run all**. It downloads PhysioNet/CinC 2017 automatically, trains `VitalGuardEcgNet`, generates thesis plots, verifies ONNX parity, and downloads `ecg_cnn.onnx` + `ecg_cnn_metrics.json`.
- **CLI Equivalent:**
  1. Download the free **PhysioNet/CinC Challenge 2017** training set (`training2017.zip`) from https://archive.physionet.org/challenge/2017/training2017.zip and unzip to `./data/cinc2017`.
  2. Run:
     ```bash
     pip install torch onnx onnxruntime scipy scikit-learn joblib
     python -m ml.train_ecg_cnn --backend pytorch --cinc2017-dir ./data/cinc2017 --epochs 25
     ```
- Copy the exported `ecg_cnn.onnx` into `ml/artifacts/ecg_cnn.onnx` locally (with `pip install onnxruntime`) OR upload it to your AWS S3 bucket (`s3://<EcgArchiveBucket>/models/ecg_cnn.onnx`) so `AiInferenceFunction` automatically picks it up!

### 3. Train Risk Predictor on Real Clinical CSV (VitalDB / MIMIC-IV / WESAD)
Export a CSV with the 25 feature columns defined in `ml/features.py` (`RISK_FEATURE_NAMES`) plus a `label` column, then run:
```bash
python -m ml.train_risk_model --dataset ./data/vitaldb_features.csv
```
