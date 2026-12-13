"""Shared data models for sensor readings, thresholds, telemetry, ECG, and alerts."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional
import time


@dataclass
class ThresholdConfig:
    min_bpm: float = 50.0
    max_bpm: float = 120.0
    min_spo2: float = 92.0
    low_temp_c: float = 35.0
    high_temp_c: float = 38.0
    anaphylaxis_bpm: float = 120.0
    anaphylaxis_spo2: float = 92.0
    fall_g_threshold: float = 2.5
    temp_calibration_offset_c: float = 0.6

    def to_dict(self) -> Dict[str, Any]:
        return {
            "minBpm": self.min_bpm,
            "maxBpm": self.max_bpm,
            "minSpo2": self.min_spo2,
            "lowTempC": self.low_temp_c,
            "highTempC": self.high_temp_c,
            "anaphylaxisBpm": self.anaphylaxis_bpm,
            "anaphylaxisSpo2": self.anaphylaxis_spo2,
            "fallGThreshold": self.fall_g_threshold,
            "tempCalibrationOffsetC": self.temp_calibration_offset_c,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ThresholdConfig":
        """Accepts either camelCase (from app/AWS) or snake_case (from config.yaml)."""
        if not data:
            return cls()
        def _pick(camel: str, snake: str, default: float) -> float:
            val = data.get(camel, data.get(snake, default))
            return float(val) if val is not None else default

        return cls(
            min_bpm=_pick("minBpm", "min_bpm", 50.0),
            max_bpm=_pick("maxBpm", "max_bpm", 120.0),
            min_spo2=_pick("minSpo2", "min_spo2", 92.0),
            low_temp_c=_pick("lowTempC", "low_temp_c", 35.0),
            high_temp_c=_pick("highTempC", "high_temp_c", 38.0),
            anaphylaxis_bpm=_pick("anaphylaxisBpm", "anaphylaxis_bpm", 120.0),
            anaphylaxis_spo2=_pick("anaphylaxisSpo2", "anaphylaxis_spo2", 92.0),
            fall_g_threshold=_pick("fallGThreshold", "fall_g_threshold", 2.5),
            temp_calibration_offset_c=_pick(
                "tempCalibrationOffsetC", "temp_calibration_offset_c", 0.6
            ),
        )


@dataclass
class ImuSample:
    timestamp: float
    ax_g: float
    ay_g: float
    az_g: float
    gx_dps: float
    gy_dps: float
    gz_dps: float


@dataclass
class TempSample:
    timestamp: float
    object_c: Optional[float]
    ambient_c: Optional[float]


@dataclass
class PpgSample:
    timestamp: float
    bpm: float
    spo2: float
    finger_present: bool


@dataclass
class AlertEvent:
    alert_type: str       # ANAPHYLAXIS, FALL_DETECTED, HYPOXIA, TACHYCARDIA, BRADYCARDIA, FEVER, HYPOTHERMIA, LEADS_OFF
    severity: str         # CRITICAL, HIGH, MEDIUM, WARNING
    message: str
    timestamp: float = field(default_factory=time.time)
    device_id: str = "vitalguard-pi-01"
    vitals: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.alert_type,
            "severity": self.severity,
            "message": self.message,
            "timestamp": round(self.timestamp, 3),
            "deviceId": self.device_id,
            "vitals": self.vitals,
        }


@dataclass
class TelemetrySnapshot:
    device_id: str
    timestamp: float
    bpm: float
    bpm_ppg: float
    bpm_ecg: float
    spo2: float
    hrv_rmssd: float
    temp_body_c: Optional[float]
    temp_ambient_c: Optional[float]
    posture: str              # UPRIGHT, LYING, ACTIVE, FALL_DETECTED
    activity_level: float     # RMS/std accel variance in g
    motion_artifact: bool
    leads_off: bool
    finger_present: bool
    fall_detected: bool
    anaphylaxis_alert: bool
    alerts: List[str] = field(default_factory=list)
    scenario: str = "LIVE"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "deviceId": self.device_id,
            "timestamp": round(self.timestamp, 3),
            "bpm": round(self.bpm, 1),
            "bpmPpg": round(self.bpm_ppg, 1),
            "bpmEcg": round(self.bpm_ecg, 1),
            "spo2": round(self.spo2, 1),
            "hrvRmssd": round(self.hrv_rmssd, 1),
            "tempBodyC": round(self.temp_body_c, 2) if self.temp_body_c is not None else None,
            "tempAmbientC": round(self.temp_ambient_c, 2) if self.temp_ambient_c is not None else None,
            "posture": self.posture,
            "activityLevel": round(self.activity_level, 3),
            "motionArtifact": self.motion_artifact,
            "leadsOff": self.leads_off,
            "fingerPresent": self.finger_present,
            "fallDetected": self.fall_detected,
            "anaphylaxisAlert": self.anaphylaxis_alert,
            "alerts": list(self.alerts),
            "scenario": self.scenario,
        }


@dataclass
class EcgChunk:
    device_id: str
    timestamp: float
    sample_rate_hz: int
    leads_off: bool
    samples_mv: List[float]
    r_peak_indices: List[int] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "deviceId": self.device_id,
            "timestamp": round(self.timestamp, 3),
            "sampleRateHz": self.sample_rate_hz,
            "leadsOff": self.leads_off,
            "samplesMv": [round(s, 4) for s in self.samples_mv],
            "rPeakIndices": list(self.r_peak_indices),
        }
