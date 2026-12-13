"""Personalized clinical alert evaluation engine with hysteresis/cooldown."""

from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple

from firmware.models import AlertEvent, ThresholdConfig


class AlertEngine:
    """Evaluates multi-sensor readings against personalized thresholds."""

    def __init__(
        self,
        device_id: str,
        thresholds: ThresholdConfig,
        cooldown_seconds: float = 15.0,
    ) -> None:
        self.device_id = device_id
        self.thresholds = thresholds
        self.cooldown_seconds = cooldown_seconds
        self._last_emitted: Dict[str, float] = {}

    def update_thresholds(self, thresholds: ThresholdConfig) -> None:
        self.thresholds = thresholds

    def evaluate(
        self,
        *,
        bpm: float,
        spo2: float,
        temp_body_c: Optional[float],
        fall_detected: bool,
        leads_off: bool,
        motion_artifact: bool,
        now: Optional[float] = None,
    ) -> Tuple[List[str], List[AlertEvent], bool]:
        """Returns (active_alert_codes, newly_triggered_events, anaphylaxis_alert)."""
        ts = time.time() if now is None else now
        t = self.thresholds

        active: List[str] = []
        candidates: List[AlertEvent] = []
        anaphylaxis = False

        vitals_ctx = {
            "bpm": round(bpm, 1),
            "spo2": round(spo2, 1),
            "tempBodyC": round(temp_body_c, 2) if temp_body_c is not None else None,
            "fallDetected": fall_detected,
        }

        # 1. Anaphylactic shock risk (multi-sensor: Tachycardia + Hypoxia)
        if bpm > t.anaphylaxis_bpm and 0 < spo2 < t.anaphylaxis_spo2:
            anaphylaxis = True
            active.append("ANAPHYLAXIS")
            extra = " + collapse detected!" if fall_detected else ""
            candidates.append(
                AlertEvent(
                    alert_type="ANAPHYLAXIS",
                    severity="CRITICAL",
                    message=(
                        f"Suspected anaphylactic shock: HR {bpm:.0f} BPM (>{t.anaphylaxis_bpm:.0f}) "
                        f"& SpO2 {spo2:.1f}% (<{t.anaphylaxis_spo2:.0f}%){extra}"
                    ),
                    timestamp=ts,
                    device_id=self.device_id,
                    vitals=vitals_ctx,
                )
            )

        # 2. Fall detected
        if fall_detected:
            active.append("FALL_DETECTED")
            candidates.append(
                AlertEvent(
                    alert_type="FALL_DETECTED",
                    severity="CRITICAL",
                    message="Fall detected by MPU-6500 (impact + horizontal immobility).",
                    timestamp=ts,
                    device_id=self.device_id,
                    vitals=vitals_ctx,
                )
            )

        # 3. Hypoxia (when not already subsumed only as label — keep independent flag too)
        if 0 < spo2 < t.min_spo2:
            active.append("HYPOXIA")
            if not anaphylaxis:
                candidates.append(
                    AlertEvent(
                        alert_type="HYPOXIA",
                        severity="HIGH",
                        message=f"Low oxygen saturation: SpO2 {spo2:.1f}% (threshold < {t.min_spo2:.0f}%).",
                        timestamp=ts,
                        device_id=self.device_id,
                        vitals=vitals_ctx,
                    )
                )

        # 4. Tachycardia / Bradycardia (suppress mild tachycardia noise if severe motion artifact)
        if bpm > t.max_bpm:
            active.append("TACHYCARDIA")
            if not anaphylaxis and not motion_artifact:
                candidates.append(
                    AlertEvent(
                        alert_type="TACHYCARDIA",
                        severity="HIGH" if bpm > (t.max_bpm + 20) else "MEDIUM",
                        message=f"Elevated heart rate: {bpm:.0f} BPM (threshold > {t.max_bpm:.0f} BPM).",
                        timestamp=ts,
                        device_id=self.device_id,
                        vitals=vitals_ctx,
                    )
                )
        elif 0 < bpm < t.min_bpm:
            active.append("BRADYCARDIA")
            candidates.append(
                AlertEvent(
                    alert_type="BRADYCARDIA",
                    severity="HIGH" if bpm < (t.min_bpm - 10) else "MEDIUM",
                    message=f"Low heart rate: {bpm:.0f} BPM (threshold < {t.min_bpm:.0f} BPM).",
                    timestamp=ts,
                    device_id=self.device_id,
                    vitals=vitals_ctx,
                )
            )

        # 5. Fever / Hypothermia from MLX90614
        if temp_body_c is not None:
            if temp_body_c >= t.high_temp_c:
                active.append("FEVER")
                candidates.append(
                    AlertEvent(
                        alert_type="FEVER",
                        severity="HIGH" if temp_body_c >= 39.5 else "MEDIUM",
                        message=f"Elevated body temperature: {temp_body_c:.1f} °C (threshold >= {t.high_temp_c:.1f} °C).",
                        timestamp=ts,
                        device_id=self.device_id,
                        vitals=vitals_ctx,
                    )
                )
            elif temp_body_c <= t.low_temp_c:
                active.append("HYPOTHERMIA")
                candidates.append(
                    AlertEvent(
                        alert_type="HYPOTHERMIA",
                        severity="HIGH",
                        message=f"Low body temperature: {temp_body_c:.1f} °C (threshold <= {t.low_temp_c:.1f} °C).",
                        timestamp=ts,
                        device_id=self.device_id,
                        vitals=vitals_ctx,
                    )
                )

        # 6. AD8232 Lead-off warning
        if leads_off:
            active.append("LEADS_OFF")
            candidates.append(
                AlertEvent(
                    alert_type="LEADS_OFF",
                    severity="WARNING",
                    message="ECG electrode disconnected (AD8232 LO+/LO- active). Check pad contact.",
                    timestamp=ts,
                    device_id=self.device_id,
                    vitals=vitals_ctx,
                )
            )

        # Apply cooldown so identical alerts don't flood cloud/BLE every second
        new_events: List[AlertEvent] = []
        for ev in candidates:
            last = self._last_emitted.get(ev.alert_type, -1e9)
            if (ts - last) >= self.cooldown_seconds:
                self._last_emitted[ev.alert_type] = ts
                new_events.append(ev)

        return active, new_events, anaphylaxis
