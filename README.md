# VitalGuard — Smart Epinephrine Auto-Injector & Multi-Sensor Health Monitoring System

- **Author:** `[Student Full Name]`
- **Supervisor(s):** `[Supervisor Name(s)]`
- **Institution:** Politehnica University of Timișoara — Faculty of Automation and Computers (UPT AC, 2026–2027)

Upgraded Raspberry Pi Zero 2 W wearable/portable health monitor migrating from the original single-sensor Firebase prototype ([legacy/](legacy/)) to a **5-sensor IoT platform** with **Bluetooth Low Energy (BLE)**, **AWS Cloud (eu-central-1)**, **3-Layer Hybrid Medical AI**, a **React Native (Expo) mobile app**, and a **companion AWS Web Dashboard**.

---

## Hardware Sensors (Raspberry Pi Zero 2 W — All 3.3V)

| Module | Interface / Address | Measurements & Features |
|---|---|---|
| **GY-MAX30100** | I2C `0x57` (`i2c-1`) | Heart Rate (PPG BPM) & Oxygen Saturation (SpO2) with finger detection |
| **AD8232 ECG Kit** + **ADS1115** | Analog → `ADS1115 A0` (`0x48`) + `LO+`/`LO-` GPIO 17/27 | 250 SPS single-lead ECG waveform, 0.5–40 Hz bandpass + 50 Hz mains notch, R-peak BPM, HRV (RMSSD) & electrode lead-off warning |
| **MLX90614 (GY-906-BAA)** | I2C `0x5A` (`i2c-3` recommended or `i2c-1`) | Non-contact IR body/skin & ambient temperature with configurable calibration offset |
| **MPU-6500 (GY-6500)** | I2C `0x68` (`i2c-1`) | 6-axis accelerometer (`±16g`) & gyroscope (`±500°/s`) for 3-stage fall detection, posture & motion-artifact flagging |

> **Safety Warning:** Always power the Raspberry Pi Zero 2 W from a **battery / USB power bank** when AD8232 ECG electrodes are attached to a human body—never from wall AC power. See [docs/WIRING_AND_SETUP.md](docs/WIRING_AND_SETUP.md).

---

## UPT AC BSc Thesis Documentation (`docs/`)

Following the **UPT AC — Ghid pentru lucrarea de licență (2026–2027)** structure, all mandatory academic deliverables live in this repository:

- **[docs/proiect.md](docs/proiect.md)** — Full theme definition, measurable objectives, how AI was used, system/hardware/software architectures, BOM cost estimate & risk matrix.
- **[docs/literatura.md](docs/literatura.md)** — Literature review with 14 verified peer-reviewed IEEE/MDPI/Nature/JACI/Allergy/PhysioNet papers (real DOIs), comparative matrix & thesis positioning.
- **[docs/evaluare.md](docs/evaluare.md)** — Quantitative evaluation plan across all 4 UPT dimensions + current automated benchmark results (25 tests & ML metrics).
- **[docs/plan-bilunar.md](docs/plan-bilunar.md)** — 16-interval bi-weekly schedule (`S1–S32`) with verifiable GitHub deliverables & `F`/`L`/`N` status.
- **[docs/discord_post.md](docs/discord_post.md)** — Ready-to-post ~1-page UPT Discord summary.
- **[docs/WIRING_AND_SETUP.md](docs/WIRING_AND_SETUP.md)** — Pin-by-pin wiring table, dual I2C setup (`i2c-1` + `i2c-3`), electrode placement & BlueZ BLE setup.
- **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** — Plain-English guide to AWS services (`eu-central-1`), BLE GATT UUIDs, MQTT topics, ECG DSP & Fall FSM.
- **[docs/diagrams/](docs/diagrams/)** — High-DPI PNG diagrams (`system_architecture.png`, `hardware_wiring_i2c.png`, `closed_loop_logic.png`, `ecg_cnn_training_curves.png`, `ecg_cnn_confusion_matrix.png`).

## Project Layout
- **[firmware/](firmware/)** — Python Raspberry Pi firmware (all 4 sensor drivers, DSP filters, fall detector, alert engine, BLE GATT peripheral, AWS IoT MQTT client, SQLite offline queue, and full multi-scenario simulator).
- **[cloud/](cloud/)** — Serverless **AWS SAM** backend (`template.yaml` + Python Lambdas for IoT Core, Cognito, API Gateway HTTP/WS, DynamoDB, S3, SNS, and AI Inference with Amazon Bedrock) **plus** `local_dev_server.py` (FastAPI + SQLite drop-in local mirror).
- **[ml/](ml/)** — **3-Layer Hybrid Medical AI** (`features.py`, `train_risk_model.py`, PyTorch 1D-CNN ONNX `train_ecg_cnn.py`, and `inference.py`) providing early deterioration risk prediction, personalized anomaly scoring, 4-class single-lead ECG rhythm classification, and clinical context explanations.
- **[mobile/](mobile/)** — **React Native (Expo + TypeScript)** phone app with Live Vitals + ECG Strip, Body Measurements & Health Metrics (BMI, WHtR, US Navy Body Fat %, BMR, Max HR), Personalized Thresholds, 20s Fall/SOS Emergency Countdown + GPS SMS/Call, BLE + AWS + Local transport switching, and Doctor PDF/CSV Report Export.
- **[web/](web/)** — Companion AWS / Local Cloud live web dashboard (canvas ECG oscilloscope, Chart.js vitals timeline, synced patient body profile, alert table, and print report).
- **[legacy/](legacy/)** — Original MAX30100 + Firebase proof-of-concept files preserved for reference.

---

## Quick Start (Full Local Demo — No Hardware or AWS Billing Required)

### 1. Start the Local Cloud Mirror & Web Dashboard (Terminal 1)
```powershell
.\.venv\Scripts\python.exe -m uvicorn cloud.local_dev_server:app --host 0.0.0.0 --port 8000
```
Open **http://localhost:8000** in your browser to view the companion live web dashboard.

### 2. Start the Multi-Sensor Raspberry Pi Simulator (Terminal 2)
```powershell
.\.venv\Scripts\python.exe -m firmware.main --simulate --scenario NORMAL
```
Supported scenarios: `NORMAL`, `EXERCISE`, `FEVER`, `ANAPHYLAXIS`, `FALL`, `BRADYCARDIA`, `LEADS_OFF`.

### 3. Start the React Native Phone App (Terminal 3)
```powershell
cd mobile
npm run start
```
Scan the QR code with **Expo Go** on Android/iOS (uses built-in Demo Mode, Local Pi Wi-Fi, or AWS Cloud). For physical **Bluetooth (BLE)** with the Raspberry Pi Zero 2 W, build an Expo Development Build (`npx expo prebuild` / EAS Build) so `react-native-ble-plx` native modules are linked.

---

## Running Automated Tests

```powershell
# Firmware DSP, Fall FSM, Alerts, PPG & BLE packet tests
.\.venv\Scripts\python.exe -m pytest -v firmware\tests\test_firmware.py

# Cloud REST API, AI Endpoints & WebSocket integration tests
.\.venv\Scripts\python.exe -m pytest -v ml\tests\test_ai_engine.py cloud\tests\test_cloud_api.py tests\test_end_to_end.py

# Mobile app TypeScript check & Body Metrics / BLE Unpacker tests
cd mobile
npm run typecheck
npm test
```

---

## Deploying to Real AWS (`eu-central-1` Frankfurt)

See step-by-step instructions in [cloud/README.md](cloud/README.md) (`sam build && sam deploy --guided` + AWS IoT Core X.509 certificate download).
