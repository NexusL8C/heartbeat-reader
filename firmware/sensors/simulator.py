"""Realistic multi-sensor physiological simulator for development, tests & thesis demos.

Generates correlated:
- Synthetic PQRST ECG waveform (250 Hz) + optional 50 Hz mains hum & baseline wander
- MAX30100 PPG BPM & SpO2
- MLX90614 body & ambient temperature
- MPU-6500 6-axis accelerometer/gyroscope including full 3-stage fall physics
"""

from __future__ import annotations

import math
import random
import time
from typing import List, Tuple

from firmware.models import ImuSample, PpgSample, TempSample

VALID_SCENARIOS = (
    "NORMAL",
    "EXERCISE",
    "FEVER",
    "ANAPHYLAXIS",
    "FALL",
    "BRADYCARDIA",
    "LEADS_OFF",
)


def synthetic_pqrst_mv(phase: float) -> float:
    """Returns realistic single-lead ECG voltage (mV) for cardiac cycle phase in [0, 1)."""
    # Gaussian lobes: (center_phase, amplitude_mv, width_sigma)
    waves = (
        (0.16, 0.14, 0.025),   # P wave
        (0.28, -0.12, 0.008),  # Q wave
        (0.30, 1.35, 0.010),   # R peak
        (0.325, -0.28, 0.010), # S wave
        (0.54, 0.30, 0.045),   # T wave
    )
    val = 0.0
    for mu, amp, sigma in waves:
        d = (phase - mu) / sigma
        val += amp * math.exp(-0.5 * d * d)
    return val


class MultiSensorSimulator:
    """Stateful generator across all 5 sensors with live scenario switching."""

    def __init__(
        self,
        ecg_sample_rate_hz: int = 250,
        imu_sample_rate_hz: int = 50,
        inject_50hz_hum: bool = True,
        seed: int | None = None,
    ) -> None:
        self.ecg_sample_rate_hz = ecg_sample_rate_hz
        self.imu_sample_rate_hz = imu_sample_rate_hz
        self.inject_50hz_hum = inject_50hz_hum
        self._rng = random.Random(seed)

        self.scenario: str = "NORMAL"
        self._scenario_started_at: float = time.monotonic()
        self._ecg_phase: float = 0.0
        self._ecg_sample_index: int = 0
        self._imu_sample_index: int = 0
        self._fall_elapsed_s: float = 0.0

    def set_scenario(self, scenario: str) -> str:
        name = scenario.strip().upper()
        if name not in VALID_SCENARIOS:
            raise ValueError(f"Unknown scenario '{scenario}'. Valid: {', '.join(VALID_SCENARIOS)}")
        self.scenario = name
        self._scenario_started_at = time.monotonic()
        self._fall_elapsed_s = 0.0
        return self.scenario

    def _target_physiology(self) -> Tuple[float, float, float, bool]:
        """Returns (target_bpm, target_spo2, target_body_temp_c, leads_off)."""
        if self.scenario == "EXERCISE":
            return 134.0, 97.5, 37.2, False
        if self.scenario == "FEVER":
            return 104.0, 96.4, 39.1, False
        if self.scenario == "ANAPHYLAXIS":
            return 138.0, 88.2, 36.1, False
        if self.scenario == "FALL":
            return 112.0, 96.8, 36.6, False
        if self.scenario == "BRADYCARDIA":
            return 43.0, 96.5, 36.3, False
        if self.scenario == "LEADS_OFF":
            return 74.0, 98.2, 36.6, True
        return 74.0, 98.6, 36.6, False

    def next_ecg_batch(self, num_samples: int) -> Tuple[List[float], bool]:
        """Generates `num_samples` raw simulated ECG samples (mV) and leads_off flag."""
        target_bpm, _, _, leads_off = self._target_physiology()
        if leads_off:
            self._ecg_sample_index += num_samples
            return [0.0] * num_samples, True

        samples: List[float] = []
        sr = float(self.ecg_sample_rate_hz)

        for _ in range(num_samples):
            t = self._ecg_sample_index / sr
            self._ecg_sample_index += 1

            # Mild respiratory sinus arrhythmia (~0.25 Hz breathing modulation)
            inst_bpm = target_bpm + 2.5 * math.sin(2.0 * math.pi * 0.25 * t)
            self._ecg_phase = (self._ecg_phase + (inst_bpm / 60.0) / sr) % 1.0

            mv = synthetic_pqrst_mv(self._ecg_phase)

            # Realistic baseline wander (0.25 Hz respiration)
            mv += 0.08 * math.sin(2.0 * math.pi * 0.25 * t)

            # Optional 50 Hz European mains hum (tests our 50 Hz notch filter)
            if self.inject_50hz_hum:
                mv += 0.06 * math.sin(2.0 * math.pi * 50.0 * t)

            # Small thermal / muscle noise (higher during exercise)
            noise_std = 0.035 if self.scenario == "EXERCISE" else 0.012
            mv += self._rng.gauss(0.0, noise_std)
            samples.append(mv)

        return samples, False

    def next_ppg_sample(self) -> PpgSample:
        target_bpm, target_spo2, _, _ = self._target_physiology()
        bpm = target_bpm + self._rng.uniform(-1.4, 1.4)
        spo2 = min(100.0, max(75.0, target_spo2 + self._rng.uniform(-0.4, 0.4)))
        return PpgSample(
            timestamp=time.time(),
            bpm=round(bpm, 1),
            spo2=round(spo2, 1),
            finger_present=True,
        )

    def next_temp_sample(self, offset_c: float = 0.0) -> TempSample:
        _, _, target_temp, _ = self._target_physiology()
        body_c = target_temp + self._rng.uniform(-0.08, 0.08) + offset_c
        amb_c = 23.2 + self._rng.uniform(-0.15, 0.15)
        return TempSample(timestamp=time.time(), object_c=round(body_c, 2), ambient_c=round(amb_c, 2))

    def next_imu_batch(self, num_samples: int) -> List[ImuSample]:
        """Generates 50 Hz MPU-6500 samples matching current activity or fall physics."""
        dt = 1.0 / float(self.imu_sample_rate_hz)
        now = time.time()
        samples: List[ImuSample] = []

        for idx in range(num_samples):
            t_sample = now - (num_samples - 1 - idx) * dt
            t = self._imu_sample_index * dt
            self._imu_sample_index += 1

            if self.scenario == "EXERCISE":
                # Rhythmic jogging acceleration (upright along Z with 2.4 Hz step cadence)
                step = math.sin(2.0 * math.pi * 2.4 * t)
                ax = 0.25 * step + self._rng.gauss(0, 0.08)
                ay = 0.20 * math.cos(2.0 * math.pi * 2.4 * t) + self._rng.gauss(0, 0.08)
                az = 1.0 + 0.55 * step + self._rng.gauss(0, 0.10)
                gx = 40.0 * step + self._rng.gauss(0, 8.0)
                gy = 35.0 * math.cos(2.0 * math.pi * 2.4 * t) + self._rng.gauss(0, 8.0)
                gz = self._rng.gauss(0, 12.0)

            elif self.scenario == "FALL":
                # Deterministic 3-stage fall sequence starting when scenario activates:
                # 0.0 - 0.5s: upright
                # 0.5 - 0.85s: free-fall (~0.25g)
                # 0.85 - 1.05s: high-G impact (~3.8g + 260 dps rotation)
                # > 1.05s: lying horizontally (gravity shifted from Z to X) + motionless
                fe = self._fall_elapsed_s
                self._fall_elapsed_s += dt

                if fe < 0.5:
                    ax, ay, az = self._rng.gauss(0, 0.02), self._rng.gauss(0, 0.02), 1.0 + self._rng.gauss(0, 0.02)
                    gx, gy, gz = self._rng.gauss(0, 2), self._rng.gauss(0, 2), self._rng.gauss(0, 2)
                elif fe < 0.85:
                    # Free-fall drop
                    ax, ay, az = 0.12, 0.10, 0.18
                    gx, gy, gz = 85.0, 110.0, 45.0
                elif fe < 1.05:
                    # Impact spike
                    ax, ay, az = 2.6, 1.9, 2.2
                    gx, gy, gz = 220.0, 180.0, 140.0
                else:
                    # Lying horizontally on floor (90° tilt: gravity on X instead of Z) & still
                    ax = 0.98 + self._rng.gauss(0, 0.015)
                    ay = 0.08 + self._rng.gauss(0, 0.015)
                    az = 0.10 + self._rng.gauss(0, 0.015)
                    gx, gy, gz = self._rng.gauss(0, 1.5), self._rng.gauss(0, 1.5), self._rng.gauss(0, 1.5)
            else:
                # Calm upright resting posture (gravity ~1g along Z axis)
                ax = 0.04 + self._rng.gauss(0, 0.015)
                ay = -0.02 + self._rng.gauss(0, 0.015)
                az = 1.0 + self._rng.gauss(0, 0.015)
                gx = self._rng.gauss(0, 1.2)
                gy = self._rng.gauss(0, 1.2)
                gz = self._rng.gauss(0, 1.2)

            samples.append(
                ImuSample(
                    timestamp=t_sample,
                    ax_g=ax,
                    ay_g=ay,
                    az_g=az,
                    gx_dps=gx,
                    gy_dps=gy,
                    gz_dps=gz,
                )
            )

        return samples
