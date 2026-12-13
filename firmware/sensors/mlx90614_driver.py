"""MLX90614 (GY-906-BAA) non-contact IR temperature sensor driver (I2C 0x5A)."""

from __future__ import annotations

from collections import deque
import logging
import statistics
import time
from typing import Deque, Optional

from firmware.models import TempSample
from firmware.sensors.i2c_lock import get_i2c_bus_lock

logger = logging.getLogger(__name__)

REG_AMBIENT_TEMP = 0x06
REG_OBJECT1_TEMP = 0x07


class Mlx90614Driver:
    """Reads ambient & body/object temperature from MLX90614 over SMBus repeated-start."""

    def __init__(
        self,
        i2c_bus: int = 3,
        address: int = 0x5A,
        skin_to_core_offset_c: float = 0.6,
        median_window: int = 5,
    ) -> None:
        self.i2c_bus = i2c_bus
        self.address = address
        self.skin_to_core_offset_c = skin_to_core_offset_c
        self._lock = get_i2c_bus_lock(i2c_bus)
        self._bus = None
        self._obj_history: Deque[float] = deque(maxlen=median_window)
        self._amb_history: Deque[float] = deque(maxlen=median_window)

    def open(self) -> None:
        from smbus2 import SMBus

        self._bus = SMBus(self.i2c_bus)
        logger.info("MLX90614 initialized on i2c-%d @ 0x%02X", self.i2c_bus, self.address)

    def close(self) -> None:
        if self._bus is not None:
            self._bus.close()
            self._bus = None

    def _read_temp_register(self, reg: int) -> Optional[float]:
        if self._bus is None:
            raise RuntimeError("MLX90614 driver not opened")
        from smbus2 import i2c_msg

        with self._lock:
            write = i2c_msg.write(self.address, [reg])
            read = i2c_msg.read(self.address, 3)
            self._bus.i2c_rdwr(write, read)
            data = list(read)

        raw = data[0] | (data[1] << 8)
        if raw & 0x8000:
            # Sensor flagged an invalid measurement
            return None

        temp_c = raw * 0.02 - 273.15
        if -20.0 <= temp_c <= 80.0:
            return temp_c
        return None

    def read(self, offset_override_c: Optional[float] = None) -> TempSample:
        """Returns smoothed (body_temp_c, ambient_temp_c)."""
        now = time.time()
        offset = self.skin_to_core_offset_c if offset_override_c is None else offset_override_c

        raw_amb = self._read_temp_register(REG_AMBIENT_TEMP)
        raw_obj = self._read_temp_register(REG_OBJECT1_TEMP)

        if raw_amb is not None:
            self._amb_history.append(raw_amb)
        if raw_obj is not None:
            self._obj_history.append(raw_obj + offset)

        body_c = statistics.median(self._obj_history) if self._obj_history else None
        amb_c = statistics.median(self._amb_history) if self._amb_history else None
        return TempSample(timestamp=now, object_c=body_c, ambient_c=amb_c)
