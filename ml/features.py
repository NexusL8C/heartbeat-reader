"""Shared feature extraction & ECG preprocessing for training AND live cloud inference.

Keeping all feature math in one module prevents training-serving skew between
offline Colab/dataset training and online AWS Lambda / local server inference.
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# Ordered tabular feature names for Model 1 (Early Deterioration & Anomaly Risk Predictor)
RISK_FEATURE_NAMES: List[str] = [
    "bpm_mean",
    "bpm_slope_per_min",
    "bpm_delta_from_resting",
    "hr_pct_of_max",
    "spo2_mean",
    "spo2_min",
    "spo2_slope_per_min",
    "hrv_rmssd_ms",
    "temp_body_c",
    "temp_slope_per_min",
    "activity_level",
    "is_resting",
    "motion_artifact_ratio",
    "age_years",
    "sex_numeric",
    "bmi",
    "whtr",
    "resting_hr",
    "allergy_count",
    "condition_count",
    "alerts_24h",
    "critical_alerts_7d",
    "hours_since_last_alert",
    "prior_anaphylaxis_count",
    "prior_fall_count",
]

RISK_CLASS_LABELS: List[str] = [
    "STABLE",
    "EARLY_STRESS_TACHYCARDIA",
    "EARLY_FEBRILE_ONSET",
    "RESPIRATORY_HYPOXIA_RISK",
    "SHOCK_ANAPHYLAXIS_RISK",
    "BRADYCARDIA_RISK",
]

# Ordered ECG rhythm feature names for the interpretable rhythm baseline model
ECG_FEATURE_NAMES: List[str] = [
    "dominant_bpm",
    "rr_mean_ms",
    "rr_std_ms",
    "rr_cv",
    "rmssd_ms",
    "pnn50",
    "qrs_width_ms",
    "qrs_amp_cv",
    "p_wave_ratio",
    "skewness",
    "kurtosis",
    "hf_noise_ratio",
    "sqi_score",
]

ECG_RHYTHM_CLASSES: List[str] = [
    "NORMAL_SINUS",
    "AFIB_IRREGULAR",
    "PVC_ECTOPIC",
    "NOISY_ARTIFACT",
]


def _safe_float(val: Any, default: float) -> float:
    try:
        if val is None:
            return default
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def calculate_age_years(dob: Optional[str]) -> float:
    if not dob:
        return 30.0
    try:
        parts = [int(p) for p in str(dob).split("-")]
        if len(parts) != 3:
            return 30.0
        now = datetime.now(timezone.utc)
        age = now.year - parts[0] - ((now.month, now.day) < (parts[1], parts[2]))
        return float(max(1, min(115, age)))
    except Exception:
        return 30.0


def _linear_slope_per_min(values: List[float], timestamps: List[float]) -> float:
    if len(values) < 2:
        return 0.0
    t0 = timestamps[0]
    xs = np.array([(t - t0) / 60.0 for t in timestamps], dtype=np.float64)
    ys = np.array(values, dtype=np.float64)
    if float(np.ptp(xs)) < 1e-4:
        return 0.0
    x_mean = xs.mean()
    y_mean = ys.mean()
    denom = float(np.sum((xs - x_mean) ** 2))
    if denom <= 1e-9:
        return 0.0
    slope = float(np.sum((xs - x_mean) * (ys - y_mean)) / denom)
    return max(-30.0, min(30.0, slope))


def extract_risk_features(
    telemetry_window: List[Dict[str, Any]],
    profile: Optional[Dict[str, Any]] = None,
    latest_measurement: Optional[Dict[str, Any]] = None,
    recent_alerts: Optional[List[Dict[str, Any]]] = None,
    now_ts: Optional[float] = None,
) -> Tuple[np.ndarray, Dict[str, float]]:
    """Extracts the 25-feature clinical risk vector from live vitals, body metrics & history."""
    prof = profile or {}
    meas = latest_measurement or {}
    alerts = recent_alerts or []
    now = now_ts if now_ts is not None else datetime.now(timezone.utc).timestamp()

    # Body measurements & demographics
    age = calculate_age_years(prof.get("dateOfBirth"))
    sex_str = str(prof.get("sex", "male")).lower()
    sex_num = 1.0 if sex_str == "male" else 0.0

    height_cm = _safe_float(meas.get("heightCm"), 175.0)
    weight_kg = _safe_float(meas.get("weightKg"), 74.0)
    waist_cm = _safe_float(meas.get("waistCm"), height_cm * 0.46)
    resting_hr = _safe_float(meas.get("restingHr"), 68.0)

    height_m = max(0.5, height_cm / 100.0)
    bmi = weight_kg / (height_m * height_m)
    whtr = waist_cm / max(50.0, height_cm)
    est_max_hr = max(110.0, 220.0 - age)

    allergy_count = float(len(prof.get("allergies") or []))
    condition_count = float(len(prof.get("conditions") or []))

    # Live + rolling vitals trends
    window = telemetry_window if telemetry_window else [{}]
    bpms = [_safe_float(w.get("bpm"), resting_hr) for w in window if _safe_float(w.get("bpm"), 0.0) > 0]
    spo2s = [_safe_float(w.get("spo2"), 98.0) for w in window if _safe_float(w.get("spo2"), 0.0) > 0]
    temps = [_safe_float(w.get("tempBodyC"), 36.6) for w in window if w.get("tempBodyC") is not None]
    hrvs = [_safe_float(w.get("hrvRmssd"), 42.0) for w in window if _safe_float(w.get("hrvRmssd"), 0.0) > 0]
    acts = [_safe_float(w.get("activityLevel"), 0.05) for w in window]
    ts_list = [_safe_float(w.get("timestamp"), now - (len(window) - i)) for i, w in enumerate(window)]

    bpm_mean = float(np.mean(bpms)) if bpms else resting_hr
    spo2_mean = float(np.mean(spo2s)) if spo2s else 98.0
    spo2_min = float(np.min(spo2s)) if spo2s else 98.0
    temp_mean = float(np.mean(temps)) if temps else 36.6
    hrv_mean = float(np.mean(hrvs)) if hrvs else 40.0
    act_mean = float(np.mean(acts)) if acts else 0.05

    # Match timestamp arrays cleanly for slopes
    bpm_ts = [ts_list[i] for i, w in enumerate(window) if _safe_float(w.get("bpm"), 0.0) > 0]
    spo2_ts = [ts_list[i] for i, w in enumerate(window) if _safe_float(w.get("spo2"), 0.0) > 0]
    temp_ts = [ts_list[i] for i, w in enumerate(window) if w.get("tempBodyC") is not None]

    bpm_slope = _linear_slope_per_min(bpms, bpm_ts) if len(bpms) >= 2 else 0.0
    spo2_slope = _linear_slope_per_min(spo2s, spo2_ts) if len(spo2s) >= 2 else 0.0
    temp_slope = _linear_slope_per_min(temps, temp_ts) if len(temps) >= 2 else 0.0

    last_posture = str(window[-1].get("posture", "UPRIGHT")).upper()
    is_resting = 1.0 if (act_mean < 0.18 and last_posture != "ACTIVE") else 0.0
    motion_artifact_ratio = float(
        sum(1 for w in window if bool(w.get("motionArtifact", False))) / max(1, len(window))
    )

    bpm_delta_from_resting = bpm_mean - resting_hr
    hr_pct_of_max = bpm_mean / est_max_hr

    # Historical incidents (past 24h & 7d)
    alerts_24h = 0.0
    critical_alerts_7d = 0.0
    prior_anaph = 0.0
    prior_fall = 0.0
    latest_alert_ts: Optional[float] = None

    for a in alerts:
        ats = _safe_float(a.get("timestamp") or a.get("alertTs"), 0.0)
        if ats <= 0:
            continue
        age_sec = max(0.0, now - ats)
        if age_sec <= 86400:
            alerts_24h += 1.0
        if age_sec <= 7 * 86400 and str(a.get("severity", "")).upper() in ("CRITICAL", "HIGH"):
            critical_alerts_7d += 1.0
        atype = str(a.get("type", "")).upper()
        if atype == "ANAPHYLAXIS":
            prior_anaph += 1.0
        elif atype == "FALL_DETECTED":
            prior_fall += 1.0
        if latest_alert_ts is None or ats > latest_alert_ts:
            latest_alert_ts = ats

    hours_since_last = min(168.0, (now - latest_alert_ts) / 3600.0) if latest_alert_ts else 168.0

    feature_map: Dict[str, float] = {
        "bpm_mean": round(bpm_mean, 2),
        "bpm_slope_per_min": round(bpm_slope, 3),
        "bpm_delta_from_resting": round(bpm_delta_from_resting, 2),
        "hr_pct_of_max": round(hr_pct_of_max, 4),
        "spo2_mean": round(spo2_mean, 2),
        "spo2_min": round(spo2_min, 2),
        "spo2_slope_per_min": round(spo2_slope, 3),
        "hrv_rmssd_ms": round(hrv_mean, 2),
        "temp_body_c": round(temp_mean, 2),
        "temp_slope_per_min": round(temp_slope, 3),
        "activity_level": round(act_mean, 3),
        "is_resting": is_resting,
        "motion_artifact_ratio": round(motion_artifact_ratio, 3),
        "age_years": age,
        "sex_numeric": sex_num,
        "bmi": round(bmi, 2),
        "whtr": round(whtr, 3),
        "resting_hr": resting_hr,
        "allergy_count": allergy_count,
        "condition_count": condition_count,
        "alerts_24h": alerts_24h,
        "critical_alerts_7d": critical_alerts_7d,
        "hours_since_last_alert": round(hours_since_last, 2),
        "prior_anaphylaxis_count": prior_anaph,
        "prior_fall_count": prior_fall,
    }

    vec = np.array([feature_map[name] for name in RISK_FEATURE_NAMES], dtype=np.float32)
    return vec, feature_map


def preprocess_ecg_for_cnn(
    samples_mv: List[float],
    sample_rate_hz: int = 250,
    target_rate_hz: int = 250,
    target_length: int = 2500,
) -> np.ndarray:
    """Resamples, detrends, z-score normalizes, and pads/crops ECG to (1, 1, target_length)."""
    arr = np.asarray(samples_mv, dtype=np.float32)
    if arr.size == 0:
        return np.zeros((1, 1, target_length), dtype=np.float32)

    # Linear resampling if dataset/source rate differs from 250 Hz (e.g., MIT-BIH 360 Hz or CinC 300 Hz)
    if sample_rate_hz != target_rate_hz and arr.size > 2:
        new_len = max(2, int(round(arr.size * (target_rate_hz / float(sample_rate_hz)))))
        x_old = np.linspace(0.0, 1.0, arr.size)
        x_new = np.linspace(0.0, 1.0, new_len)
        arr = np.interp(x_new, x_old, arr).astype(np.float32)

    # Remove DC offset and Z-score normalize
    arr = arr - float(np.mean(arr))
    std = float(np.std(arr))
    if std > 1e-5:
        arr = arr / std

    # Clip extreme electrode-pop spikes (> 6 sigma)
    arr = np.clip(arr, -6.0, 6.0)

    # Pad or take most recent target_length samples
    if arr.size >= target_length:
        arr = arr[-target_length:]
    else:
        pad = np.zeros(target_length - arr.size, dtype=np.float32)
        arr = np.concatenate([pad, arr])

    return arr.reshape(1, 1, target_length)


def extract_ecg_rhythm_features(
    samples_mv: List[float],
    sample_rate_hz: int = 250,
) -> Tuple[np.ndarray, Dict[str, float]]:
    """Extracts 13 interpretable cardiac rhythm & signal-quality features from an ECG strip."""
    arr = np.asarray(samples_mv, dtype=np.float64)
    n = arr.size
    if n < sample_rate_hz * 2:
        empty_map = {k: 0.0 for k in ECG_FEATURE_NAMES}
        return np.zeros(len(ECG_FEATURE_NAMES), dtype=np.float32), empty_map

    # Remove DC mean
    sig = arr - np.mean(arr)
    std = float(np.std(sig))
    if std < 1e-4:
        # Flatline / leads-off
        flat_map = {k: 0.0 for k in ECG_FEATURE_NAMES}
        flat_map["hf_noise_ratio"] = 1.0
        flat_map["sqi_score"] = 0.0
        return np.array([flat_map[k] for k in ECG_FEATURE_NAMES], dtype=np.float32), flat_map

    norm = sig / std

    # High-frequency energy ratio via FFT (QRS energy lives mostly in 2..35 Hz; >40 Hz = EMG/noise)
    fft_mag = np.abs(np.fft.rfft(norm)) ** 2
    freqs = np.fft.rfftfreq(n, d=1.0 / float(sample_rate_hz))
    total_pow = float(np.sum(fft_mag)) + 1e-9
    ecg_band_pow = float(np.sum(fft_mag[(freqs >= 1.0) & (freqs <= 35.0)]))
    hf_pow = float(np.sum(fft_mag[freqs > 40.0]))
    hf_noise_ratio = hf_pow / total_pow

    # Higher-order statistics (clean ECG has strong positive kurtosis & positive skewness from R-peaks)
    skewness = float(np.mean(norm ** 3))
    kurtosis = float(np.mean(norm ** 4))

    # Simple R-peak detection on normalized signal (refractory 240 ms)
    min_dist = max(1, int(0.24 * sample_rate_hz))
    peak_thresh = max(1.6, float(np.percentile(norm, 95)) * 0.72)
    peaks: List[int] = []
    i = 1
    while i < n - 1:
        if norm[i] > peak_thresh and norm[i] >= norm[i - 1] and norm[i] >= norm[i + 1]:
            # Refine peak inside small local neighborhood
            end = min(n, i + int(0.06 * sample_rate_hz))
            best = i + int(np.argmax(norm[i:end]))
            if not peaks or (best - peaks[-1]) >= min_dist:
                peaks.append(best)
                i = best + min_dist
                continue
        i += 1

    # Compute RR intervals & rhythm irregularity metrics
    if len(peaks) >= 3:
        rr_ms = np.diff(peaks) * (1000.0 / float(sample_rate_hz))
        valid_rr = rr_ms[(rr_ms >= 250.0) & (rr_ms <= 2200.0)]
    else:
        valid_rr = np.array([], dtype=np.float64)

    if valid_rr.size >= 2:
        rr_mean = float(np.mean(valid_rr))
        rr_std = float(np.std(valid_rr))
        rr_cv = rr_std / max(1.0, rr_mean)
        rr_diffs = np.diff(valid_rr)
        rmssd = float(np.sqrt(np.mean(rr_diffs ** 2))) if rr_diffs.size > 0 else 0.0
        pnn50 = float(np.mean(np.abs(rr_diffs) > 50.0)) if rr_diffs.size > 0 else 0.0
        dominant_bpm = 60000.0 / max(200.0, float(np.median(valid_rr)))
    else:
        rr_mean, rr_std, rr_cv, rmssd, pnn50, dominant_bpm = 0.0, 0.0, 1.0, 0.0, 0.0, 0.0

    # Estimate QRS width & amplitude variability (PVCs have wider QRS & higher beat amplitude variance)
    qrs_widths: List[float] = []
    peak_amps: List[float] = []
    p_wave_vals: List[float] = []
    for p in peaks:
        amp = float(norm[p])
        peak_amps.append(amp)
        half = amp * 0.35
        l = p
        while l > 0 and norm[l] > half and (p - l) < int(0.15 * sample_rate_hz):
            l -= 1
        r = p
        while r < n - 1 and norm[r] > half and (r - p) < int(0.15 * sample_rate_hz):
            r += 1
        qrs_widths.append((r - l) * (1000.0 / float(sample_rate_hz)))

        # Look for P-wave bump 100..220 ms before R-peak (diminished in AFib!)
        p_start = max(0, p - int(0.22 * sample_rate_hz))
        p_end = max(0, p - int(0.08 * sample_rate_hz))
        if p_end > p_start + 3:
            p_wave_vals.append(float(np.max(norm[p_start:p_end])) / max(0.5, amp))

    qrs_width_ms = float(np.percentile(qrs_widths, 80)) if qrs_widths else 0.0
    qrs_amp_cv = float(np.std(peak_amps) / (np.mean(peak_amps) + 1e-6)) if len(peak_amps) >= 2 else 0.0
    p_wave_ratio = float(np.median(p_wave_vals)) if p_wave_vals else 0.0

    # Signal Quality Index (0..1)
    band_score = min(1.0, ecg_band_pow / max(1e-6, total_pow))
    kurt_score = 1.0 if kurtosis >= 4.5 else max(0.0, (kurtosis - 2.0) / 2.5)
    peak_score = 1.0 if len(peaks) >= 3 else len(peaks) / 3.0
    sqi_score = max(0.0, min(1.0, 0.45 * band_score + 0.35 * kurt_score + 0.20 * peak_score - 0.8 * hf_noise_ratio))

    fmap: Dict[str, float] = {
        "dominant_bpm": round(dominant_bpm, 1),
        "rr_mean_ms": round(rr_mean, 1),
        "rr_std_ms": round(rr_std, 1),
        "rr_cv": round(rr_cv, 4),
        "rmssd_ms": round(rmssd, 1),
        "pnn50": round(pnn50, 3),
        "qrs_width_ms": round(qrs_width_ms, 1),
        "qrs_amp_cv": round(qrs_amp_cv, 3),
        "p_wave_ratio": round(p_wave_ratio, 3),
        "skewness": round(skewness, 3),
        "kurtosis": round(kurtosis, 3),
        "hf_noise_ratio": round(hf_noise_ratio, 4),
        "sqi_score": round(sqi_score, 3),
    }

    vec = np.array([fmap[k] for k in ECG_FEATURE_NAMES], dtype=np.float32)
    return vec, fmap
