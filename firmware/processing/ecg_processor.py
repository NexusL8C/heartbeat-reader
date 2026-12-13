"""Real-time ECG signal processing: 0.5-40 Hz bandpass, 50 Hz notch, R-peak BPM & HRV."""

from __future__ import annotations

from collections import deque
import math
import statistics
from typing import Deque, List, Tuple


class BiquadFilter:
    """Direct Form II Transposed 2nd-order IIR biquad filter (pure Python, zero deps)."""

    def __init__(self, b0: float, b1: float, b2: float, a0: float, a1: float, a2: float) -> None:
        self.b0 = b0 / a0
        self.b1 = b1 / a0
        self.b2 = b2 / a0
        self.a1 = a1 / a0
        self.a2 = a2 / a0
        self.z1 = 0.0
        self.z2 = 0.0

    def reset(self) -> None:
        self.z1 = 0.0
        self.z2 = 0.0

    def step(self, x: float) -> float:
        y = self.b0 * x + self.z1
        self.z1 = self.b1 * x - self.a1 * y + self.z2
        self.z2 = self.b2 * x - self.a2 * y
        return y

    @classmethod
    def highpass(cls, fc_hz: float, fs_hz: float, q: float = 0.70710678) -> "BiquadFilter":
        w0 = 2.0 * math.pi * fc_hz / fs_hz
        cos_w = math.cos(w0)
        alpha = math.sin(w0) / (2.0 * q)
        b0 = (1.0 + cos_w) / 2.0
        b1 = -(1.0 + cos_w)
        b2 = (1.0 + cos_w) / 2.0
        return cls(b0, b1, b2, 1.0 + alpha, -2.0 * cos_w, 1.0 - alpha)

    @classmethod
    def lowpass(cls, fc_hz: float, fs_hz: float, q: float = 0.70710678) -> "BiquadFilter":
        w0 = 2.0 * math.pi * fc_hz / fs_hz
        cos_w = math.cos(w0)
        alpha = math.sin(w0) / (2.0 * q)
        b0 = (1.0 - cos_w) / 2.0
        b1 = 1.0 - cos_w
        b2 = (1.0 - cos_w) / 2.0
        return cls(b0, b1, b2, 1.0 + alpha, -2.0 * cos_w, 1.0 - alpha)

    @classmethod
    def notch(cls, f0_hz: float, fs_hz: float, q: float = 20.0) -> "BiquadFilter":
        w0 = 2.0 * math.pi * f0_hz / fs_hz
        cos_w = math.cos(w0)
        alpha = math.sin(w0) / (2.0 * q)
        return cls(1.0, -2.0 * cos_w, 1.0, 1.0 + alpha, -2.0 * cos_w, 1.0 - alpha)


class EcgProcessor:
    """Filters raw AD8232/ADS1115 ECG samples and extracts R-peaks, BPM, and HRV (RMSSD)."""

    def __init__(
        self,
        sample_rate_hz: int = 250,
        mains_notch_hz: float = 50.0,
    ) -> None:
        self.sample_rate_hz = sample_rate_hz
        self.mains_notch_hz = mains_notch_hz

        self._hp = BiquadFilter.highpass(0.5, float(sample_rate_hz))
        self._lp = BiquadFilter.lowpass(min(40.0, sample_rate_hz * 0.42), float(sample_rate_hz))
        self._notch = (
            BiquadFilter.notch(mains_notch_hz, float(sample_rate_hz), q=20.0)
            if 0 < mains_notch_hz < (sample_rate_hz / 2.0)
            else None
        )

        # Pan-Tompkins-inspired R-peak detection state
        self._sample_idx = 0
        self._prev_y = 0.0
        self._mwi_size = max(5, int(0.10 * sample_rate_hz))
        self._sq_window: Deque[float] = deque(maxlen=self._mwi_size)
        self._sq_sum = 0.0

        # Rolling filtered signal & envelope for adaptive threshold
        self._env_window: Deque[float] = deque(maxlen=int(2.0 * sample_rate_hz))
        self._refractory_samples = int(0.26 * sample_rate_hz)  # Caps max HR ~230 BPM
        self._last_peak_idx = -self._refractory_samples
        self._in_peak = False
        self._peak_candidate_val = -1e9
        self._peak_candidate_idx = -1

        self._rr_intervals_s: Deque[float] = deque(maxlen=10)
        self.bpm_ecg: float = 0.0
        self.hrv_rmssd_ms: float = 0.0

    def reset(self) -> None:
        self._hp.reset()
        self._lp.reset()
        if self._notch is not None:
            self._notch.reset()
        self._prev_y = 0.0
        self._sq_window.clear()
        self._sq_sum = 0.0
        self._env_window.clear()
        self._in_peak = False
        self._rr_intervals_s.clear()
        self.bpm_ecg = 0.0
        self.hrv_rmssd_ms = 0.0

    def _filter_sample(self, x: float) -> float:
        y = self._hp.step(x)
        y = self._lp.step(y)
        if self._notch is not None:
            y = self._notch.step(y)
        return y

    def process_batch(self, raw_samples_mv: List[float], leads_off: bool = False) -> Tuple[List[float], List[int]]:
        """Filters a batch of ECG samples and returns (filtered_mv, r_peak_indices_in_batch)."""
        if leads_off:
            self.reset()
            return [0.0] * len(raw_samples_mv), []

        filtered: List[float] = []
        batch_peaks: List[int] = []
        batch_start_idx = self._sample_idx

        for x in raw_samples_mv:
            y = self._filter_sample(x)
            filtered.append(y)

            # Derivative + square + moving window integration
            diff = y - self._prev_y
            self._prev_y = y
            sq = diff * diff

            if len(self._sq_window) == self._mwi_size:
                self._sq_sum -= self._sq_window[0]
            self._sq_window.append(sq)
            self._sq_sum += sq
            mwi = self._sq_sum / len(self._sq_window)

            self._env_window.append(mwi)

            # Wait at least 0.5s for filters to settle before triggering peaks
            if len(self._env_window) >= int(0.5 * self.sample_rate_hz):
                max_env = max(self._env_window)
                mean_env = sum(self._env_window) / len(self._env_window)
                threshold = max(0.0005, mean_env + 0.35 * (max_env - mean_env))

                if mwi > threshold and (self._sample_idx - self._last_peak_idx) >= self._refractory_samples:
                    if not self._in_peak:
                        self._in_peak = True
                        self._peak_candidate_val = y
                        self._peak_candidate_idx = self._sample_idx
                    elif y > self._peak_candidate_val:
                        self._peak_candidate_val = y
                        self._peak_candidate_idx = self._sample_idx
                elif self._in_peak and mwi < threshold * 0.65:
                    # Finalize confirmed R-peak
                    self._in_peak = False
                    peak_idx = self._peak_candidate_idx
                    if self._last_peak_idx > 0:
                        rr_s = (peak_idx - self._last_peak_idx) / float(self.sample_rate_hz)
                        if 0.27 <= rr_s <= 2.0:  # 30..222 BPM physiological bounds
                            self._rr_intervals_s.append(rr_s)
                            self._update_metrics()
                    self._last_peak_idx = peak_idx

                    rel_idx = peak_idx - batch_start_idx
                    if 0 <= rel_idx < len(raw_samples_mv):
                        batch_peaks.append(rel_idx)

            self._sample_idx += 1

        return filtered, batch_peaks

    def _update_metrics(self) -> None:
        if len(self._rr_intervals_s) < 2:
            return
        median_rr = statistics.median(self._rr_intervals_s)
        if median_rr > 0:
            self.bpm_ecg = round(60.0 / median_rr, 1)

        if len(self._rr_intervals_s) >= 3:
            rr_list = list(self._rr_intervals_s)
            diffs_sq = [(rr_list[i] - rr_list[i - 1]) ** 2 for i in range(1, len(rr_list))]
            rmssd_s = math.sqrt(sum(diffs_sq) / len(diffs_sq))
            self.hrv_rmssd_ms = round(rmssd_s * 1000.0, 1)
