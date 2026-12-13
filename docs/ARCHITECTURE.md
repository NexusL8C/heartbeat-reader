# VitalGuard — System Architecture & Reference Manual

This document explains the end-to-end architecture in plain language, including how the Raspberry Pi firmware, Bluetooth Low Energy (BLE), AWS Cloud backend, React Native mobile app, and companion web viewer work together.

---

## 1. Plain-English Guide to the AWS Services Used

Because we migrated away from Firebase to **AWS (Amazon Web Services)**, here is what each AWS piece does and why it exists:

| AWS Term | What It Actually Is (Plain English) | Why VitalGuard Needs It |
|---|---|---|
| **AWS Region (`eu-central-1` — Frankfurt)** | The physical Amazon data center where your cloud runs. | Closest major AWS region to Romania (~25–35 ms latency) and supports all IoT/serverless services. |
| **AWS IoT Core** | A secure message broker (MQTT) specifically built for IoT hardware like Raspberry Pi. | Lets your Raspberry Pi securely send live vitals/ECG using device certificates and receive updated thresholds via a **Device Shadow** (a cloud JSON mirror of device settings). |
| **Amazon Cognito** | AWS's built-in user login & account system. | Handles user registration, email/password sign-in, and secure login tokens (JWT) so only authorized users see your health data. |
| **Amazon API Gateway** | The front door (HTTPS REST + WebSocket URLs) that your phone app and web dashboard talk to. | Exposes `/profile`, `/measurements`, `/thresholds`, `/sessions`, `/alerts`, and a live `wss://` WebSocket stream for real-time vitals. |
| **AWS Lambda** | Small serverless Python functions that run only when a request or sensor message arrives. | Zero idle server cost; automatically processes Pi messages, saves data, and serves the phone/web apps. |
| **Amazon DynamoDB** | AWS's fast serverless NoSQL database. | Stores user profiles, body measurements history, sessions, and alerts (practically $0 on AWS Free Tier / On-Demand). |
| **Amazon S3** | Cloud file storage (like a programmable Google Drive for apps). | Stores large raw ECG waveform files and exported doctor PDFs/CSVs cheaply without bloating the database. |
| **Amazon SNS** | AWS notification service. | Sends emergency notifications/alerts when critical conditions (anaphylaxis, fall) trigger in the cloud. |
| **AWS SAM (`template.yaml`)** | "Infrastructure as Code" blueprint file. | Creates all of the AWS services above automatically with a single command (`sam deploy --guided`) instead of clicking through 50 menus. |

> **Local Development Mirror (`cloud/local_dev_server.py`)**
> While developing or presenting offline, you don't need an AWS credit card or cloud deployment right away. `cloud/local_dev_server.py` runs the **exact same REST & WebSocket API** locally using Python + SQLite so both the mobile app and web viewer work immediately. When you are ready for AWS, you deploy `cloud/template.yaml` and update one URL in `.env`.

---

## 2. Signal Processing & Clinical Algorithms (`firmware/processing/`)

### ECG Filtering & R-Peak Detection (`ecg_processor.py`)
1. **Sampling**: ADS1115 runs in continuous conversion mode at **250 SPS** (16-bit resolution, PGA `±4.096V`).
2. **DC Removal & Bandpass (0.5–40 Hz)**: Second-order IIR high-pass (0.5 Hz) removes respiration baseline wander; second-order IIR low-pass (40 Hz) removes high-frequency EMG/muscle artifacts.
3. **50 Hz Notch Filter**: Second-order IIR biquad notch filter centered at **50 Hz** ($Q = 30$) removes European/Romanian AC mains hum.
4. **R-Peak Detection (Pan-Tompkins inspired)**: Differentiate → square → moving-window integration (150 ms) → adaptive threshold with 250 ms refractory period (caps valid HR at 240 BPM).
5. **Derived Metrics**:
   - `bpm_ecg`: Computed from median RR interval over the last 5–8 beats.
   - `hrv_rmssd_ms`: Root mean square of successive RR interval differences (a standard autonomic stress/recovery metric).
   - **Cross-check**: Compares `bpm_ecg` with `bpm_ppg` (MAX30100) and flags motion artifacts when MPU-6500 movement variance is elevated.

### 3-Stage Fall & Posture Detection (`fall_detector.py`)
Running at **50 Hz** on MPU-6500 (`±16g` accel, `±500°/s` gyro):
1. **Stage 1 — Free-Fall / Drop Window**: Resultant acceleration magnitude $a = \sqrt{a_x^2 + a_y^2 + a_z^2}$ drops below `0.50g` (or sudden sharp transition into high impact).
2. **Stage 2 — Impact Spike**: Within 600 ms, acceleration spikes above `fall_g_threshold` (default `2.5g`) accompanied by high angular velocity ($|\vec{\omega}| > 120^\circ/\text{s}$).
3. **Stage 3 — Post-Impact Orientation & Immobility**: Over the next 2.5 seconds, gravity vector tilt changes by $> 45^\circ$ (upright → lying) and motion variance stays low (`< 0.15g`), distinguishing real falls from sitting down quickly or jumping.
4. **Mobile Safety Escalation**: The phone app opens a **20-second audible/vibrating countdown** ("Are you OK?") so false alarms can be cancelled before triggering emergency SMS/call actions.

### Personalized Alert Engine (`alert_engine.py`)
All thresholds can be auto-derived from the user's body profile (e.g., age-based max HR $220 - \text{age}$) or manually customized in the app and synced to the Pi via BLE / AWS IoT Device Shadow:
- **Anaphylactic Shock Risk (CRITICAL)**: `bpm > anaphylaxis_bpm` (default 120) **AND** `spo2 < anaphylaxis_spo2` (default 92%) — severity boosted if accompanied by `FALL_DETECTED` or sudden skin temperature drop.
- **Fall Detected (CRITICAL)**: Confirmed by MPU-6500 3-stage state machine.
- **Hypoxia (HIGH)**: `spo2 < min_spo2` (default 92%).
- **Tachycardia / Bradycardia (MEDIUM/HIGH)**: `bpm > max_bpm` or `0 < bpm < min_bpm`.
- **Fever / Hypothermia (MEDIUM/HIGH)**: `temp_body_c >= high_temp_c` (default 38.0°C) or `<= low_temp_c` (default 35.0°C).
- **ECG Leads Off (INFO/WARNING)**: `LO+` or `LO-` GPIO reads `HIGH`.

---

## 3. Bluetooth Low Energy (BLE) GATT Specification

Device advertised local name: **`VitalGuard-Pi`**
Primary Service UUID: **`12340000-1234-5678-1234-56789abcdef0`**

| Characteristic | UUID | Properties | Payload Format |
|---|---|---|---|
| **Vitals Telemetry** | `12340001-1234-5678-1234-56789abcdef0` | Read, Notify (1 Hz) | UTF-8 compact JSON telemetry snapshot |
| **ECG Waveform Stream** | `12340002-1234-5678-1234-56789abcdef0` | Notify (10 Hz) | Binary little-endian: `<HH` (`seq: uint16`, `sr_hz: uint16`) + `25 × int16` filtered ECG microvolts (54 bytes total) |
| **Critical Alerts** | `12340003-1234-5678-1234-56789abcdef0` | Notify, Indicate | UTF-8 JSON alert event (`type`, `severity`, `message`, `vitals`, `timestamp`) |
| **Device Config** | `12340004-1234-5678-1234-56789abcdef0` | Read, Write | UTF-8 JSON personalized thresholds & temp calibration offset |

---

## 4. Telemetry & MQTT Topic Schemas

### MQTT Topics (AWS IoT Core)
- `vitals/{deviceId}/telemetry` — Published at 1 Hz:
```json
{
  "deviceId": "vitalguard-pi-01",
  "timestamp": 1765567200.125,
  "bpm": 74.2,
  "bpmPpg": 74.0,
  "bpmEcg": 74.4,
  "spo2": 98.4,
  "hrvRmssd": 42.5,
  "tempBodyC": 36.6,
  "tempAmbientC": 23.1,
  "posture": "UPRIGHT",
  "activityLevel": 0.08,
  "motionArtifact": false,
  "leadsOff": false,
  "fingerPresent": true,
  "fallDetected": false,
  "alerts": [],
  "scenario": "LIVE"
}
```
- `vitals/{deviceId}/ecg` — Published every 0.5–1.0 s (batched array of 125–250 samples in mV):
```json
{
  "deviceId": "vitalguard-pi-01",
  "timestamp": 1765567200.125,
  "sampleRateHz": 250,
  "leadsOff": false,
  "samplesMv": [0.02, 0.05, 0.14, 1.12, -0.28, "..."]
}
```
- `vitals/{deviceId}/alerts` — Published immediately on state transitions.
- `$aws/things/{deviceId}/shadow/update` — Syncs personalized alert thresholds from the app to the Pi.

---

## 5. Body Measurements & Derived Health Metrics (`mobile/src/utils/bodyMetrics.ts`)

| Metric | Formula / Method | Clinical Purpose |
|---|---|---|
| **BMI** | $\text{weight (kg)} / (\text{height (m)})^2$ | WHO underweight / normal / overweight / obese classification |
| **Waist-to-Height Ratio (WHtR)** | $\text{waist (cm)} / \text{height (cm)}$ | Cardiometabolic risk screening (healthy `< 0.50`) |
| **Estimated Body Fat %** | US Navy circumference method (height, waist, neck; + hip for female) | Body composition tracking beyond BMI |
| **BMR** | Mifflin-St Jeor equation (weight, height, age, biological sex) | Daily resting energy expenditure (kcal/day) |
| **Age-Predicted Max HR** | $220 - \text{age}$ (plus Tanaka $208 - 0.7 \times \text{age}$ reference) | Auto-personalizes tachycardia / exercise alert thresholds |
