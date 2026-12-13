# Literature Review & State of the Art (`docs/literatura.md`)

- **Student:** `[Student Full Name]`
- **Supervisor(s):** `[Supervisor Name(s)]`
- **Scope:** 14 Verified Peer-Reviewed Scientific Articles, Comparative Matrix & Thesis Positioning

---

## 1. Search Methodology

Scientific literature was queried across internationally recognized peer-reviewed venues (**IEEE Xplore / IEEE Transactions on Biomedical Engineering / IEEE SENSORS**, **MDPI Sensors / Micromachines / Electronics**, **Nature Portfolio — Scientific Data**, **Computing in Cardiology / PhysioNet**, **Journal of Allergy and Clinical Immunology (JACI)**, **Allergy**, and **PLoS ONE**) using Boolean keyword combinations:
- `("anaphylaxis" OR "epinephrine auto-injector") AND ("wearable" OR "intramuscular" OR "IoT")`
- `("AD8232" OR "single-lead ECG") AND ("1D CNN" OR "PhysioNet 2017") AND ("arrhythmia")`
- `("fall detection") AND ("accelerometer" AND "gyroscope") AND ("threshold" OR "machine learning")`
- `("MAX30100" OR "MAX30102" OR "MLX90614") AND ("IoT health monitoring" OR "PPG motion artifact")`

---

## 2. Reading Sheets (14 Verified Peer-Reviewed Articles)

### [1] Simons, F. E. R., Gu, X., & Simons, K. J. (2001)
- **Reference:** *Epinephrine absorption in adults: intramuscular versus subcutaneous injection.* Journal of Allergy and Clinical Immunology (JACI), 108(5), 871–873. DOI: `10.1067/mai.2001.119409`
- **Problem:** Determine the optimal delivery route and anatomical site for emergency epinephrine administration in anaphylaxis.
- **Method & Data:** Clinical pharmacokinetic comparison of intramuscular (IM) injection into the anterolateral thigh (*vastus lateralis*) vs. subcutaneous (SC) and upper-arm injection in adults.
- **Results & Metrics:** Peak plasma epinephrine concentrations ($C_{\max}$) were significantly higher ($P < 0.01$) and achieved much faster via IM thigh injection (~15 mm penetration depth).
- **Limitations & Relevance:** Establishes the core biomechanical benchmark (14–16 mm penetration depth and rapid release) for our closed-loop auto-injector stage.

### [2] Umasunthar, T., Procktor, V., Gore, S., et al. (2015)
- **Reference:** *Patients' ability to treat anaphylaxis using adrenaline autoinjectors: a randomized controlled trial.* Allergy, 70(7), 855–863. DOI: `10.1111/all.12628`
- **Problem:** Quantify patient and caregiver failure rates when operating conventional mechanical epinephrine auto-injectors under crisis conditions.
- **Method & Data:** Randomized controlled trial evaluating simulated emergency administration across multiple commercial injector models.
- **Results & Metrics:** A high proportion of participants failed to administer the dose correctly or on time due to panic, hesitation, or device-handling mistakes.
- **Limitations & Relevance:** Provides direct clinical justification for our fail-safe automated intervention mode with a human-in-the-loop cancelable grace period.

### [3] Kotb, Y., Khattab, D., Ibrahim, O., Haroun, A., Fawzi, F., & Serry, M. (2022)
- **Reference:** *Subcutaneous Remote Auto-Injector for Smartwatch Monitored Anaphylaxis.* 2022 IEEE SENSORS. DOI: `10.1109/SENSORS52175.2022.9967364`
- **Problem:** Shorten anaphylaxis intervention time using a wearable remote auto-injector triggered by smartwatch vital signs.
- **Method & Hardware:** IoT smartwatch (HR/SpO2) paired wirelessly with a miniaturized injector featuring automated post-dose needle retraction.
- **Results & Metrics:** Demonstrates feasibility of wireless closed-loop triggering and safe needle retraction.
- **Limitations & Relevance:** Uses slower subcutaneous delivery rather than IM, and relies on a wireless smartwatch trigger as a single point of failure; our design executes deterministic multi-sensor detection locally on the Pi Zero 2 W.

### [4] Bittner, B., Schmit Chiesi, C., Kharawala, S., Kaur, G., & Schmidt, J. (2019)
- **Reference:** *Connected drug delivery devices to complement drug treatments: potential to facilitate disease management in home setting.* Medical Devices: Evidence and Research, 12, 101–127. DOI: `10.2147/MDER.S198943`
- **Problem:** Evaluate the shift from isolated mechanical injectors to connected BLE/cloud drug-delivery ecosystems for home care.
- **Method:** Systematic review of wireless architectures, adherence tracking, user alerting, and power constraints.
- **Results & Metrics:** Highlights automatic event logging, mobile notifications, and structured clinician reporting as essential adoption drivers.
- **Limitations & Relevance:** Informs our dual BLE + AWS Cloud architecture and doctor-ready clinical PDF export in the React Native app.

### [5] Pan, J., & Tompkins, W. J. (1985)
- **Reference:** *A Real-Time QRS Detection Algorithm.* IEEE Transactions on Biomedical Engineering, BME-32(3), 230–236. DOI: `10.1109/TBME.1985.325532`
- **Problem:** Reliably detect QRS complexes (R-peaks) in real time under baseline wander, EMG noise, and power-line interference.
- **Method & Data:** Bandpass filtering, differentiation, squaring, moving-window integration, and adaptive thresholds benchmarked on the MIT-BIH Arrhythmia Database.
- **Results & Metrics:** 99.3% QRS detection accuracy on MIT-BIH with low computational overhead suitable for embedded processors.
- **Limitations & Relevance:** Directly guides `firmware/processing/ecg_processor.py` (0.5–40 Hz bandpass + 50 Hz notch + R-peak BPM and HRV RMSSD extraction).

### [6] Elgendi, M., Norton, I., Brearley, M., Abbott, D., & Schuurmans, D. (2013)
- **Reference:** *Systolic Peak Detection in Acceleration Photoplethysmograms Measured from Emergency Responders in Tropical Conditions.* PLoS ONE, 8(10), e76585. DOI: `10.1371/journal.pone.0076585`
- **Problem:** Extract reliable pulse rates from optical PPG waveforms subjected to motion and thermal stress.
- **Method & Data:** Digital filtering and dynamic moving-window peak detection validated on field PPG recordings from emergency responders.
- **Results & Metrics:** >99% sensitivity and positive predictivity on clean segments while exposing PPG vulnerability to severe motion.
- **Limitations & Relevance:** Motivates upgrading our `MAX30100` driver with moving-average smoothing, IR finger-contact gating, ECG HR fusion, and IMU motion flagging.

### [7] Clifford, G. D., Liu, C., Moody, B., et al. (2017)
- **Reference:** *AF Classification from a Short Single Lead ECG Recording: the PhysioNet/Computing in Cardiology Challenge 2017.* Computing in Cardiology (CinC), Vol. 44. DOI: `10.22489/CinC.2017.065-469`
- **Problem:** Automatically classify short (9–60 s) wearable single-lead ECG recordings into Normal Sinus, Atrial Fibrillation, Other Rhythm, and Too Noisy.
- **Method & Data:** 8,528 single-lead ECG strips (300 Hz) recorded on portable consumer sensors.
- **Results & Metrics:** Top challenge $F_1$ scores ~0.83–0.85; demonstrated the necessity of an explicit `Noisy` class for wearable ECG hardware.
- **Limitations & Relevance:** Matches our `AD8232` single-lead modality directly and defines both the 4-class taxonomy and clinical benchmark dataset for Layer 2 AI (`ml/train_ecg_cnn.py`).

### [8] Hsieh, C.-H., Li, Y.-S., Hwang, B.-J., & Hsiao, C.-H. (2020)
- **Reference:** *Detection of Atrial Fibrillation Using 1D Convolutional Neural Network.* Sensors (MDPI), 20(7), 2136. DOI: `10.3390/s20072136`
- **Problem:** Avoid the heavy compute cost of 2D spectrogram conversions when classifying single-lead ECG rhythms.
- **Method & Data:** End-to-end 1D-CNN with length normalization evaluated directly on PhysioNet/CinC 2017 time-series recordings.
- **Results & Metrics:** Competitive classification performance with compact parameter count and fast inference latency.
- **Limitations & Relevance:** Inspires our compact ~115K-parameter Residual 1D-CNN (`VitalGuardEcgNet`) exported to ONNX for serverless AWS Lambda execution.

### [9] Özdemir, A. T., & Barshan, B. (2014)
- **Reference:** *Detecting Falls with Wearable Sensors Using Machine Learning Techniques.* Sensors (MDPI), 14(6), 10691–10708. DOI: `10.3390/s140610691`
- **Problem:** Separate real falls from activities of daily living (ADLs) using wearable inertial measurement units.
- **Method & Data:** 2,520 trials across 14 volunteers wearing tri-axial accelerometer, gyroscope, and magnetometer modules; evaluated 6 ML classifiers over 4 s windows.
- **Results & Metrics:** >99% sensitivity, specificity, and accuracy for k-NN and LSM in controlled trials.
- **Limitations & Relevance:** Based on simulated lab falls; validates combining accelerometer and gyroscope sensing (`MPU-6500`) to detect sudden collapse.

### [10] Palmerini, L., Klenk, J., Becker, C., & Chiari, L. (2020)
- **Reference:** *Accelerometer-Based Fall Detection Using Machine Learning: Training and Testing on Real-World Falls.* Sensors (MDPI), 20(22), 6479. DOI: `10.3390/s20226479`
- **Problem:** Quantify the real-world performance gap between lab-simulated falls and free-living elderly falls.
- **Method & Data:** 143 real-world falls from the FARSEEING repository evaluated with multiphase fall-model features (pre-impact, impact, post-impact).
- **Results & Metrics:** >80% sensitivity, 64.6% F-measure, 0.56 false alarms/hour—proving multiphase models outperform naive single-threshold detectors.
- **Limitations & Relevance:** Directly justifies our 3-stage `FallDetector` FSM (free-fall → rotational impact → tilt > 45° + 2 s immobility) paired with a 20 s cancelable mobile countdown.

### [11] Costanzo, S., & Flores, A. (2020)
- **Reference:** *A Non-Contact Integrated Body-Ambient Temperature Sensors Platform to Contrast COVID-19.* Electronics (MDPI), 9(10), 1658. DOI: `10.3390/electronics9101658`
- **Problem:** Improve non-contact infrared skin-temperature accuracy across varying ambient environments.
- **Method & Hardware:** `MLX90614` infrared thermopile combined with ambient-temperature compensation algorithms.
- **Results & Metrics:** Substantially reduced environmental drift compared to uncompensated raw IR object readings.
- **Limitations & Relevance:** Guides our dual ambient + body readout, configurable `skin_to_core_offset_c`, and 5-sample median smoothing in `mlx90614_driver.py`.

### [12] Heaney, J., Buick, J., Hadi, M. U., & Soin, N. (2022)
- **Reference:** *Internet of Things-Based ECG and Vitals Healthcare Monitoring System.* Micromachines (MDPI), 13(12), 2153. DOI: `10.3390/mi13122153`
- **Problem:** Build an affordable IoT hardware-software system tracking ECG, SpO2, heart rate, and temperature for remote monitoring.
- **Method & Hardware:** Embedded multi-sensor node streaming vitals via Wi-Fi to a remote web dashboard.
- **Results & Metrics:** Demonstrated continuous multi-parameter remote cardiovascular monitoring at low hardware cost.
- **Limitations & Relevance:** Lacks offline BLE portability, IMU fall/artifact detection, personalized body-metric calibration, predictive AI, and closed-loop intervention.

### [13] Islam, M. R., et al. (2023)
- **Reference:** *Deep Learning-Based IoT System for Remote Monitoring and Early Detection of Health Issues in Real-Time.* Sensors (MDPI), 23(11), 5204. DOI: `10.3390/s23115204`
- **Problem:** Combine multi-sensor IoT acquisition with cloud deep learning for early cardiac/respiratory anomaly detection.
- **Method & Hardware:** `MAX30100`, `AD8232`, and IR temperature sensor publishing over MQTT to a cloud attention-CNN server.
- **Results & Metrics:** High real-time heartbeat classification accuracy and automated cloud alerting.
- **Limitations & Relevance:** Closest existing architecture to our sensing/MQTT layer, yet lacks IMU fall/motion tracking, offline BLE gateway operation, personalized body profile (BMI/BMR/allergies), and closed-loop intervention.

### [14] Lee, H.-C., Park, Y., Yoon, S. B., Yang, S. M., Park, D., & Jung, C.-W. (2022)
- **Reference:** *VitalDB, a high-fidelity multi-parameter vital signs database in surgical patients.* Scientific Data (Nature Portfolio), 9, 279. DOI: `10.1038/s41597-022-01411-5`
- **Problem:** Provide an open-access high-resolution multi-parameter physiological dataset for medical ML research.
- **Method & Data:** 6,388 clinical cases with 500 Hz waveforms (ECG, PPG) and multi-vital trends (HR, SpO2, temperature, BP).
- **Results & Metrics:** Widely adopted open benchmark for predicting clinical deterioration, hypoxia, and shock.
- **Limitations & Relevance:** Target open clinical dataset for retraining Layer 1 (`ml/train_risk_model.py`) with real patient deterioration trajectories.

---

## 3. Comparative Matrix

| Reference / System | Biometric Sensors | IMU Fall & Motion Flag | Connectivity & Cloud | AI & Body Personalization | Emergency & Intervention | Key Limitations |
|---|---|---|---|---|---|---|
| **Commercial Auto-Injectors** [1, 2] | None | No | None | No | Manual IM (~15 mm) | No monitoring; high failure rate during panic/syncope |
| **Kotb et al. (2022)** [3] | Smartwatch HR + SpO2 | Limited | Wireless bridge | Fixed thresholds | Auto SC injector + SMS | Slower SC route; wireless single point of failure |
| **Bittner et al. (2019)** [4] | None | No | BLE + App (Smart case) | No | Case-open GPS alert | Cannot detect crisis if patient collapses before opening case |
| **Pan & Tompkins [5] / Elgendi [6]** | ECG / PPG | No | Embedded / Offline | Classical DSP only | No | Signal algorithms only; no complete IoT platform |
| **Clifford [7] / Hsieh [8]** | Single-lead ECG | No | Offline / Cloud | 1D-CNN 4-class AFib | No | Isolated ECG; no SpO2, temp, IMU, or body profile |
| **Özdemir [9] / Palmerini [10]** | IMU only | Yes (Multiphase/ML) | Local | Fall classifier only | No | No vital signs (HR/SpO2/ECG/temp) |
| **Costanzo & Flores (2020)** [11] | MLX90614 IR Temp | No | Local / IoT | Ambient compensation | Fever alert | Single modality (temperature only) |
| **Heaney et al. (2022)** [12] | ECG + SpO2 + Temp | No | Wi-Fi + Web | Simple thresholds | Web dashboard | No BLE offline, no IMU, no AI, no body metrics |
| **Islam et al. (2023)** [13] | MAX30100 + AD8232 + IR | No | Wi-Fi + MQTT | Cloud attention-CNN | Cloud alert | No IMU/fall, no BLE offline, no BMI/allergy personalization, no closed-loop actuation |
| **VitalDB (Lee et al., 2022)** [14] | Hospital ECG + PPG + Temp | No | Open dataset | Clinical ML support | N/A | Clinical dataset (not wearable hardware) |
| **Proposed VitalGuard System** | **MAX30100 + AD8232/ADS1115 + MLX90614** | **Yes (MPU-6500 3-Stage FSM + Artifact Flag)** | **Dual BLE GATT Offline + AWS Serverless (IoT/Lambda/DDB/S3)** | **3-Layer AI (Risk + 1D-CNN ONNX + Bedrock) + Body Metrics (BMI/BMR/Allergies)** | **20 s Grace Modal + Fail-Safe IM + 112 Call + GPS SMS + Doctor PDF** | **Academic prototype (requires physical sensor calibration & CinC 2017/VitalDB retraining)** |

---

## 4. Thesis Positioning

The 14 reviewed works reveal clear fragmentation across the field: anaphylaxis auto-injectors ([1]–[4]) lack multi-sensor physiological fusion and motion-artifact suppression; IoT multi-sensor monitors ([12], [13]) lack offline portable BLE sync, IMU fall/collapse detection ([9], [10]), and body-profile personalization; and medical AI benchmarks ([7], [8], [14]) operate decoupled from real-time safety loops.

**Proposed Technical Contributions:**
1. **Collision-free 5-sensor edge acquisition** (dual-I2C `i2c-1` + `i2c-3`) executing deterministic, offline-safe anaphylaxis and 3-stage fall detection directly on Raspberry Pi Zero 2 W.
2. **Dual-path BLE GATT + AWS Serverless Cloud (`eu-central-1`)** with SQLite offline persistence and mobile-gateway batch synchronization.
3. **Personalized body-metrics engine** inside a React Native mobile app (BMI, WHtR, US Navy Body Fat %, BMR, Max HR) that dynamically tunes device alert thresholds and exports clinical PDF reports with embedded ECG strips.
4. **Transparent 3-Layer Cloud AI** (Early Deterioration Risk + 1D-CNN ONNX ECG Classifier + Amazon Bedrock Clinical Explainer) augmenting deterministic edge safety rules without introducing cloud latency into critical life-safety decisions.
