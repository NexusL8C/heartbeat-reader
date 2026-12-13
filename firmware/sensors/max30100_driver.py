"""MAX30100 pulse oximeter driver (I2C 0x57) with timestamped BPM & SpO2 calculation."""

from __future__ import annotations

from collections import deque
import logging
import time
from typing import Deque, Optional, Tuple

from firmware.models import PpgSample
from firmware.sensors.i2c_lock import get_i2c_bus_lock

logger = logging.getLogger(__name__)

# MAX30100 Register Map
REG_FIFO_WR_PTR = 0x02
REG_OVF_COUNTER = 0x03
REG_FIFO_RD_PTR = 0x04
REG_FIFO_DATA = 0x05
REG_MODE_CONFIG = 0x06
REG_SPO2_CONFIG = 0x07
REG_LED_CONFIG = 0x09

MODE_SPO2 = 0x03
MODE_SHUTDOWN = 0x80


class Max30100Driver:
    """Reads raw IR/Red FIFO samples from GY-MAX30100 and computes accurate BPM + SpO2."""

    def __init__(
        self,
        i2c_bus: int = 1,
        address: int = 0x57,
        finger_ir_threshold: int = 10000,
        window_seconds: float = 4.0,
        sample_rate_hz: int = 100,
    ) -> None:
        self.i2c_bus = i2c_bus
        self.address = address
        self.finger_ir_threshold = finger_ir_threshold
        self.sample_rate_hz = sample_rate_hz
        self._lock = get_i2c_bus_lock(i2c_bus)
        self._bus = None

        max_samples = int(window_seconds * sample_rate_hz)
        self._ir_buf: Deque[int] = deque(maxlen=max_samples)
        self._red_buf: Deque[int] = deque(maxlen=max_samples)
        self._ts_buf: Deque[float] = deque(maxlen=max_samples)

    def open(self) -> None:
        from smbus2 import SMBus  # Imported lazily so Windows dev/simulator needs no smbus2

        self._bus = SMBus(self.i2c_bus)
        with self._lock:
            # Clear FIFO pointers
            self._bus.write_byte_data(self.address, REG_FIFO_WR_PTR, 0x00)
            self._bus.write_byte_data(self.address, REG_OVF_COUNTER, 0x00)
            self._bus.write_byte_data(self.address, REG_FIFO_RD_PTR, 0x00)
            # 100 Hz, 1600 us pulse width (16-bit), high-res enabled
            self._bus.write_byte_data(self.address, REG_SPO2_CONFIG, 0x47)
            # Red 24 mA, IR 24 mA
            self._bus.write_byte_data(self.address, REG_LED_CONFIG, 0x77)
            # Enable SpO2 mode
            self._bus.write_byte_data(self.address, REG_MODE_CONFIG, MODE_SPO2)
        logger.info("MAX30100 initialized on i2c-%d @ 0x%02X", self.i2c_bus, self.address)

    def close(self) -> None:
        if self._bus is not None:
            try:
                with self._lock:
                    self._bus.write_byte_data(self.address, REG_MODE_CONFIG, MODE_SHUTDOWN)
            except Exception:
                pass
            self._bus.close()
            self._bus = None

    def read_fifo_raw(self) -> int:
        """Drains available samples from MAX30100 FIFO and returns count read."""
        if self._bus is None:
            raise RuntimeError("MAX30100 driver not opened")

        with self._lock:
            wr_ptr = self._bus.read_byte_data(self.address, REG_FIFO_WR_PTR) & 0x0F
            rd_ptr = self._bus.read_byte_data(self.address, REG_FIFO_RD_PTR) & 0x0F
            count = (wr_ptr - rd_ptr) & 0x0F
            if count == 0:
                return 0

            now = time.monotonic()
            dt = 1.0 / max(1, self.sample_rate_hz)
            for idx in range(count):
                raw = self._bus.read_i2c_block_data(self.address, REG_FIFO_DATA, 4)
                ir = (raw[0] << 8) | raw[1]
                red = (raw[2] << 8) | raw[3]
                sample_ts = now - (count - 1 - idx) * dt
                self._ir_buf.append(ir)
                self._red_buf.append(red)
                self._ts_buf.append(sample_ts)
            return count

    def compute_vitals(self) -> PpgSample:
        """Computes timestamped BPM and SpO2 from the current sliding window."""
        now = time.time()
        if len(self._ir_buf) < 40:
            return PpgSample(timestamp=now, bpm=0.0, spo2=0.0, finger_present=False)

        ir_list = list(self._ir_buf)
        red_list = list(self._red_buf)
        ts_list = list(self._ts_buf)

        bpm, spo2, finger_present = calculate_ppg_vitals(
            ir_list, red_list, ts_list, finger_ir_threshold=self.finger_ir_threshold
        )
        return PpgSample(timestamp=now, bpm=bpm, spo2=spo2, finger_present=finger_present)


def calculate_ppg_vitals(
    ir_data: list[int],
    red_data: list[int],
    timestamps: list[float],
    finger_ir_threshold: int = 10000,
) -> Tuple[float, float, bool]:
    """Pure function for accurate PPG BPM & SpO2 calculation using real timestamps."""
    n = len(ir_data)
    if n < 30 or len(red_data) != n or len(timestamps) != n:
        return 0.0, 0.0, False

    ir_dc = sum(ir_data) / n
    red_dc = sum(red_data) / n

    if ir_dc < finger_ir_threshold or red_dc <= 0:
        return 0.0, 0.0, False

    # 5-point moving average smooths high-frequency LED quantization noise
    ir_smooth = [
        sum(ir_data[max(0, i - 2) : min(n, i + 3)]) / (min(n, i + 3) - max(0, i - 2))
        for i in range(n)
    ]

    ir_ac = max(ir_smooth) - min(ir_smooth)
    red_ac = max(red_data) - min(red_data)

    if ir_ac <= 10:
        return 0.0, 0.0, True

    # Standard empirical SpO2 calibration curve
    ratio = (red_ac / red_dc) / (ir_ac / ir_dc)
    spo2 = max(70.0, min(100.0, 110.0 - 25.0 * ratio))

    # Local peak detection with 300ms refractory period (caps HR at 200 BPM)
    dc_center = sum(ir_smooth) / n
    peak_times: list[float] = []
    min_refractory_s = 0.30
    threshold = dc_center + 0.15 * (max(ir_smooth) - dc_center)

    for i in range(1, n - 1):
        if ir_smooth[i] > threshold and ir_smooth[i] >= ir_smooth[i - 1] and ir_smooth[i] > ir_smooth[i + 1]:
            t = timestamps[i]
            if not peak_times or (t - peak_times[-1]) >= min_refractory_s:
                peak_times.append(t)

    if len(peak_times) < 2:
        return 0.0, round(spo2, 1), True

    intervals = [
        peak_times[i] - peak_times[i - 1]
        for i in range(1, len(peak_times))
        if 0.28 <= (peak_times[i] - peak_times[i - 1]) <= 1.8
    ]
    if not intervals:
        return 0.0, round(spo2, 1), True

    intervals.sort()
    median_rr = intervals[len(intervals) // 2]
    bpm = max(35.0, min(210.0, 60.0 / median_rr))
    return round(bpm, 1), round(spo2, 1), True
