"""3-stage MPU-6500 fall detection, posture classifier & motion-artifact estimator."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
from typing import Deque, Optional

from firmware.models import ImuSample


@dataclass
class FallStatus:
    posture: str              # UPRIGHT, LYING, ACTIVE, FALL_DETECTED
    activity_level: float     # Acceleration std dev in g
    motion_artifact: bool     # True when high movement may distort PPG/ECG
    fall_detected: bool
    last_impact_g: float


class FallDetector:
    """50 Hz finite-state machine detecting real falls vs normal movement.

    Stages:
    1. Free-fall / rapid drop (|a| < 0.55g) OR abrupt high-G impact (> fall_g_threshold)
    2. High-G impact spike (|a| > fall_g_threshold) + angular velocity spike (> 110 dps)
    3. Post-impact orientation change (> 45° tilt from upright) + immobility for ~2.0s
    """

    def __init__(
        self,
        sample_rate_hz: int = 50,
        fall_g_threshold: float = 2.5,
        free_fall_g: float = 0.55,
        immobility_confirm_s: float = 2.0,
    ) -> None:
        self.sample_rate_hz = sample_rate_hz
        self.fall_g_threshold = fall_g_threshold
        self.free_fall_g = free_fall_g
        self.immobility_confirm_s = immobility_confirm_s

        self._mag_window: Deque[float] = deque(maxlen=sample_rate_hz)       # 1.0 s
        self._tilt_window: Deque[float] = deque(maxlen=sample_rate_hz * 2)  # 2.0 s

        self._state: str = "IDLE"  # IDLE, FREE_FALL, POST_IMPACT, FALL_CONFIRMED
        self._state_ts: float = 0.0
        self._baseline_tilt_deg: float = 0.0
        self._last_impact_g: float = 0.0
        self._immobile_since: Optional[float] = None
        self._posture: str = "UPRIGHT"
        self._fall_confirmed: bool = False

    def set_threshold(self, fall_g_threshold: float) -> None:
        self.fall_g_threshold = max(1.6, min(6.0, float(fall_g_threshold)))

    def reset_fall(self) -> None:
        self._state = "IDLE"
        self._fall_confirmed = False
        self._immobile_since = None
        self._last_impact_g = 0.0

    def update(self, sample: ImuSample) -> FallStatus:
        t = sample.timestamp
        mag = math.sqrt(sample.ax_g ** 2 + sample.ay_g ** 2 + sample.az_g ** 2)
        gyro_mag = math.sqrt(sample.gx_dps ** 2 + sample.gy_dps ** 2 + sample.gz_dps ** 2)

        # Tilt angle relative to vertical Z axis (0° = upright along Z, 90° = horizontal lying)
        cos_z = max(-1.0, min(1.0, abs(sample.az_g) / max(mag, 0.05)))
        tilt_deg = math.degrees(math.acos(cos_z))

        self._mag_window.append(mag)
        self._tilt_window.append(tilt_deg)

        activity_level = self._compute_std(self._mag_window)
        motion_artifact = activity_level > 0.22

        # Classify instantaneous posture when not in confirmed fall
        if not self._fall_confirmed:
            if activity_level > 0.25:
                self._posture = "ACTIVE"
            elif tilt_deg >= 55.0:
                self._posture = "LYING"
            else:
                self._posture = "UPRIGHT"

        # State machine transitions
        if self._state == "IDLE":
            if mag < self.free_fall_g:
                self._state = "FREE_FALL"
                self._state_ts = t
                self._baseline_tilt_deg = self._recent_baseline_tilt()
            elif mag >= self.fall_g_threshold and gyro_mag >= 110.0:
                self._state = "POST_IMPACT"
                self._state_ts = t
                self._last_impact_g = mag
                self._baseline_tilt_deg = self._recent_baseline_tilt()
                self._immobile_since = None

        elif self._state == "FREE_FALL":
            if mag >= self.fall_g_threshold:
                self._state = "POST_IMPACT"
                self._state_ts = t
                self._last_impact_g = mag
                self._immobile_since = None
            elif (t - self._state_ts) > 1.0:
                # False drop (no impact followed)
                self._state = "IDLE"

        elif self._state == "POST_IMPACT":
            if mag > self._last_impact_g:
                self._last_impact_g = mag

            elapsed = t - self._state_ts
            # Ignore immediate impact reverberation for 0.4s
            if elapsed >= 0.4:
                tilt_change = abs(tilt_deg - self._baseline_tilt_deg)
                is_horizontal = tilt_deg >= 50.0 or tilt_change >= 45.0
                is_still = activity_level < 0.16 and gyro_mag < 35.0

                if is_horizontal and is_still:
                    if self._immobile_since is None:
                        self._immobile_since = t
                    elif (t - self._immobile_since) >= self.immobility_confirm_s:
                        self._state = "FALL_CONFIRMED"
                        self._fall_confirmed = True
                        self._posture = "FALL_DETECTED"
                else:
                    self._immobile_since = None

            if elapsed > (self.immobility_confirm_s + 4.5) and not self._fall_confirmed:
                # Person stood back up or kept walking -> not a fall
                self._state = "IDLE"

        elif self._state == "FALL_CONFIRMED":
            # Auto-clear if person stands fully upright and moves normally again
            if tilt_deg < 30.0 and activity_level < 0.25 and (t - self._state_ts) > 8.0:
                self.reset_fall()
                self._posture = "UPRIGHT"

        return FallStatus(
            posture=self._posture,
            activity_level=activity_level,
            motion_artifact=motion_artifact,
            fall_detected=self._fall_confirmed,
            last_impact_g=round(self._last_impact_g, 2),
        )

    def _recent_baseline_tilt(self) -> float:
        if len(self._tilt_window) < 10:
            return 10.0
        # Average oldest third of tilt window (pre-event posture)
        sample_slice = list(self._tilt_window)[: max(5, len(self._tilt_window) // 3)]
        return sum(sample_slice) / len(sample_slice)

    @staticmethod
    def _compute_std(values: Deque[float]) -> float:
        n = len(values)
        if n < 2:
            return 0.0
        mean = sum(values) / n
        var = sum((v - mean) ** 2 for v in values) / n
        return math.sqrt(var)
