# Smart Epinephrine Auto-Injector & Multi-Sensor Health Monitoring System (VitalGuard)

- **Student:** `[Student Full Name]`
- **Supervisor(s):** `[Supervisor Name(s)]`
- **Institution:** Politehnica University of Timișoara — Faculty of Automation and Computers (UPT AC, 2026–2027)
- **Document:** Detailed Theme Definition (`docs/proiect.md`)

---

## 1. Background and Problem Statement

Anaphylaxis is a severe, rapid-onset, potentially fatal systemic allergic reaction involving airway constriction, acute hypoxia, hypotension, and cardiovascular collapse. Intramuscular (IM) epinephrine injected into the anterolateral thigh (*vastus lateralis*) is the clinically established first-line intervention (Simons et al., 2001), where every minute of delay significantly increases mortality.

Conventional commercial auto-injectors (e.g., EpiPen) suffer from three critical limitations:
1. **Manual-only deployment:** Clinical trials (Umasunthar et al., 2015) show that panic, hesitation, motor impairment, or sudden loss of consciousness frequently prevent patients or bystanders from administering the dose in time.
2. **Single-sensor fragility in existing prototypes:** Wearable prototypes relying solely on photoplethysmography (PPG) heart rate or SpO2 suffer from motion artifacts during daily activity and cannot distinguish vigorous exercise from resting tachycardia or syncopal collapse.
3. **Lack of cloud-backed personalization & emergency coordination:** Existing mechanical injectors and simple smart cases operate without continuous biometric monitoring, user-specific body-metric calibration (age, resting HR, BMI, documented allergies), or automated GPS-tagged emergency escalation.

---

## 2. Measurable Objectives and Deliverables

| # | Measurable Technical Objective | Verifiable Deliverable / Acceptance Target |
|---|---|---|
| **O1** | **5-Sensor Multi-Modal Edge Acquisition on Raspberry Pi Zero 2 W** integrating `MAX30100/30102` (PPG HR/SpO2), `AD8232 + ADS1115` (250 SPS 1-lead ECG + lead-off), `MLX90614` (IR body/ambient temp), and `MPU-6500` (50 Hz 6-axis IMU) with zero I2C collisions. | Modular Python drivers (`firmware/sensors/`), dual-I2C (`i2c-1` + `i2c-3`) wiring spec (`docs/WIRING_AND_SETUP.md`), HR MAE `< 3 BPM`, SpO2 MAE `< 2%`, 50 Hz mains attenuation `> 25 dB`. |
| **O2** | **Offline-Capable Closed-Loop Safety & Fall/Anaphylaxis FSM** fusing PPG+ECG HR, SpO2, skin temperature, and 3-stage IMU fall detection with a cancelable 20–30 s human-in-the-loop countdown before actuation/escalation. | Real-time DSP & FSM (`firmware/processing/`), SQLite offline ring buffer, 0 unannounced false actuations under 2-hour motion test, edge detection latency `< 200 ms`. |
| **O3** | **Dual-Path Connectivity: Direct BLE + AWS Serverless Cloud (`eu-central-1`)** eliminating Firebase in favor of BlueZ BLE GATT peripheral streaming (for portable offline use) and AWS IoT Core (MQTT TLS + Device Shadow) + Cognito + API Gateway (HTTP/WS) + DynamoDB + S3 + SNS. | Reproducible AWS SAM IaC (`cloud/template.yaml`), Lambda handlers (`cloud/lambdas/`), local FastAPI/SQLite cloud mirror (`cloud/local_dev_server.py`), end-to-end alert latency `< 10 s`. |
| **O4** | **Cross-Platform Mobile App & Companion AWS Web Viewer** supporting live ECG oscilloscope rendering, body measurements input (BMI, WHtR, US Navy Body Fat %, BMR, Max HR), auto-personalized alert thresholds, 112/GPS SMS escalation, and Doctor PDF/CSV export. | React Native (Expo + TypeScript) app (`mobile/`), AWS Web Dashboard (`web/`), verified TypeScript compilation (0 errors) and automated utility/BLE-decoding tests. |
| **O5** | **3-Layer Cloud Predictive Medical AI** combining live vital trends, body profile, allergies, and prior incidents (Layer 1: Early Deterioration Risk + Anomaly), single-lead ECG rhythm classification (Layer 2: 1D-CNN ONNX / RF baseline), and clinical context explanation (Layer 3: Amazon Bedrock). | Training & inference pipeline (`ml/`), `POST /ai/analyze` & `GET /ai/history` endpoints, reproducible metrics (`ml/artifacts/*.json`), Macro-F1 `≥ 0.85` on real PhysioNet/CinC 2017 ECG benchmark. |

---

## 3. How AI Was Used

Following UPT AC academic transparency requirements, AI plays two clearly separated roles:

### 3.1 AI Inside the Product (3-Layer Cloud Predictive Architecture)
Because the Raspberry Pi Zero 2 W (512 MB RAM, no GPU) must prioritize deterministic, low-latency safety rules and battery life, predictive AI runs serverlessly in **AWS Cloud (`eu-central-1`)** where full longitudinal context (vital trends, body measurements, allergies, and past alerts) is stored:
- **Layer 1 — Personalized Early Deterioration & Anomaly Predictor:** `HistGradientBoostingClassifier` + `IsolationForest` trained on 25 engineered features (vital slopes, HR delta from personal resting HR, IMU activity level, age, sex, BMI, WHtR, allergy count, 24 h / 7 d incident counts). Explicitly distinguishes healthy vigorous exercise from resting deterioration.
- **Layer 2 — Single-Lead ECG Rhythm Classifier:** Compact Residual **1D-CNN** (`VitalGuardEcgNet`, **326,332 parameters**, trained on 8,528 real PhysioNet/CinC 2017 recordings — **77.73% accuracy**, **0.7393** official 3-class CinC F1, **81.4% AFib recall** — exported to ONNX for serverless Lambda inference) + interpretable Random Forest rhythm baseline classifying 10-second `AD8232` strips into `NORMAL_SINUS`, `AFIB_IRREGULAR`, `PVC_ECTOPIC`, and `NOISY_ARTIFACT`.
- **Layer 3 — Clinical Context Explainer:** **Amazon Bedrock** (`eu.amazon.nova-lite-v1:0`, with deterministic offline fallback) synthesizes Layer 1 & Layer 2 structured outputs with the user's allergies, medications, and body profile into plain-English insights and safe next steps—strictly framed as non-diagnostic wellness decision support.

### 3.2 AI-Assisted Engineering & Verification Methodology
AI coding tools were used responsibly during engineering for architecture trade-off analysis, boilerplate scaffolding (AWS SAM IaC, React Native screens, Python sensor register wrappers), unit-test generation, and documentation structuring. Every algorithm, hardware register address, DSP filter coefficient, and scientific DOI citation was independently verified via datasheets, live web/DOI lookup, and automated test suites (`22/22` Python tests + `3/3` Mobile tests + `tsc --noEmit`).

---

## 4. Solution and Architecture

![System Architecture](diagrams/system_architecture.png)

### 4.1 Hardware & Dual-I2C Architecture
![Hardware Wiring and Dual-I2C Bus](diagrams/hardware_wiring_i2c.png)

All five sensor modules run on **3.3 V logic** with zero I2C address collisions:
- **Primary Hardware Bus `i2c-1` (GPIO 2 SDA / GPIO 3 SCL, 400 kHz):** `ADS1115` (`0x48`, 250 SPS continuous ADC reading `AD8232 OUTPUT`), `MAX30100/30102` (`0x57`, 100 Hz PPG), `MPU-6500` (`0x68`, 50 Hz IMU, `NCS` pulled HIGH to `3.3 V` to select I2C mode).
- **Secondary Software Bus `i2c-3` (GPIO 23 SDA / GPIO 24 SCL, ~100 kHz overlay):** `MLX90614 GY-906-BAA` (`0x5A`, 1 Hz IR body + ambient temp) isolated onto a bit-banged software bus to avoid Broadcom hardware I2C SMBus clock-stretching conflicts and bus contention with 250 SPS ECG acquisition.
- **Digital GPIO:** `AD8232 LO+` → `GPIO 17` (Pin 11), `LO-` → `GPIO 27` (Pin 13) for real-time electrode disconnect detection; MOSFET driver + solenoid latch + piezo buzzer + physical hardware abort button for the closed-loop auto-injector actuation stage.

### 4.2 Closed-Loop Processing & Decision Flow
![Closed-Loop Logic Flow](diagrams/closed_loop_logic.png)

---

## 5. Hardware, Software, Licenses, and Estimated Costs

### 5.1 Bill of Materials (Estimated Hardware Cost)

| Component | Interface / Spec | Est. Cost (RON / EUR) | Status |
|---|---|---|---|
| Raspberry Pi Zero 2 W | Quad-core ARM Cortex-A53, 512 MB, Wi-Fi/BLE 4.2 | ~95 RON (~19 EUR) | Acquired |
| GY-MAX30100 / MAX30102 | I2C `0x57`, 3.3 V PPG HR + SpO2 | ~25 RON (~5 EUR) | Acquired |
| MLX90614 GY-906-BAA | I2C `0x5A`, 3.3 V Non-contact IR Temp | ~45 RON (~9 EUR) | Ordered |
| MPU-6500 GY-6500 | I2C `0x68`, 6-axis Accel (`±16g`) + Gyro | ~20 RON (~4 EUR) | Ordered |
| ADS1115 16-bit 4-ch ADC | I2C `0x48`, PGA `±4.096 V`, 250 SPS | ~25 RON (~5 EUR) | Ordered |
| AD8232 ECG Kit + Cable + Pads | Analog + `LO+`/`LO-`, 3-lead electrodes | ~45 RON (~9 EUR) | Ordered |
| Actuation & Safety Bench Parts | 5 V Power Bank, MOSFET/Solenoid, 100 µF cap, breadboard | ~90 RON (~18 EUR) | Planned / Partial |
| **Total Hardware Prototype** | — | **~345 RON (~69 EUR)** | — |

### 5.2 Software Stack, Cloud Services & Licensing
- **Edge Firmware (Open Source):** Python 3, `smbus2`, `gpiozero`, `bless` (BlueZ BLE GATT), `paho-mqtt`, `websockets`, `sqlite3`, pure-Python IIR biquad DSP.
- **Cloud Infrastructure (AWS Serverless — `eu-central-1` Frankfurt):** AWS SAM (`template.yaml`), AWS IoT Core, Cognito, API Gateway (HTTP + WebSocket), Lambda (Python 3.12), DynamoDB (On-Demand), S3, SNS, Amazon Bedrock (`eu.amazon.nova-lite-v1:0`). Estimated student/demo cost: **~$0–$2/month** (scale-to-zero serverless).
- **AI / ML Stack:** `numpy`, `scikit-learn`, `joblib`, PyTorch + ONNX (`torch.onnx.export` + `onnxruntime`) targeting PhysioNet/CinC 2017 and VitalDB.
- **Mobile & Web Clients:** React Native (Expo SDK 52, TypeScript, Expo Router, Zustand, `react-native-svg`, `react-native-ble-plx`, `expo-location`, `expo-print`, `expo-sharing`) + Companion HTML5 Canvas / Chart.js Web Dashboard.

---

## 6. Feasibility, Scope Boundaries, and Technical Risks

### 6.1 Scope Boundaries (Included vs. Excluded)
- **Included:** Full 5-sensor hardware integration & DSP, 3-stage fall detection, offline-capable BLE + AWS cloud sync, cross-platform phone app with body measurements & PDF clinical export, 3-layer cloud AI pipeline, and bench-level simulated/phantom actuation testing.
- **Excluded (Regulatory & Safety Delimitation):** Clinical human trials, live drug/epinephrine injection into humans, and CE/FDA medical device certification. All outputs and AI scores are strictly labeled as an academic prototype for wellness decision support.

### 6.2 Technical Risk Matrix & Mitigations

| Identified Risk | Impact | Likelihood | Concrete Mitigation Implemented |
|---|---|---|---|
| **Electrical hazard during AD8232 ECG testing** | Critical | Low | Mandatory **battery / USB power bank only** rule whenever electrodes touch skin (never wall AC); documented as safety gate. |
| **False-positive actuation or alarm during exercise** | Critical | Medium | Multi-modal fusion (PPG + ECG cross-check + MPU-6500 activity artifact flag) + mandatory **20–30 s cancelable grace period** + hardware abort button. |
| **I2C bus lockup from MLX90614 clock-stretching** | High | High | Isolate MLX90614 onto dedicated software bus **`i2c-3`** (GPIO 23/24) + per-bus thread mutex (`i2c_lock.py`) for `i2c-1`. |
| **50 Hz European mains hum & motion artifacts in ECG** | High | High | Real-time 0.5–40 Hz Butterworth bandpass + **50 Hz IIR biquad notch filter** (`Q = 20`) + `LO+`/`LO-` GPIO lead-off gating + SQI check. |
| **Network outage during acute emergency** | High | Medium | Deterministic detection & countdown run 100% locally on Pi; direct **BLE GATT** works without Wi-Fi; **SQLite offline ring buffer** replays events upon reconnect. |
| **ML domain shift (hospital datasets vs. AD8232)** | Medium | Medium | Identical 250 Hz resampling, 0.5–40 Hz filtering, Z-score normalization in `ml/features.py` + noise augmentation + deterministic safety rules kept independent of AI. |
| **Expo Go native Bluetooth limitation** | Medium | High | Clean `TransportManager` abstraction supports `DEMO`, `LOCAL_WS`, and `AWS_CLOUD` inside Expo Go, while compiling `react-native-ble-plx` in Expo Development Build for live BLE. |
