"""MPU-6500 (GY-6500) 6-axis accelerometer + gyroscope driver (I2C 0x68)."""

from __future__ import annotations

import logging
import struct
import time

from firmware.models import ImuSample
from firmware.sensors.i2c_lock import get_i2c_bus_lock

logger = logging.getLogger(__name__)

# MPU-6500 Register Map
REG_SMPLRT_DIV = 0x19
REG_CONFIG = 0x1A
REG_GYRO_CONFIG = 0x1B
REG_ACCEL_CONFIG = 0x1C
REG_ACCEL_CONFIG2 = 0x1D
REG_ACCEL_XOUT_H = 0x3B
REG_PWR_MGMT_1 = 0x6B
REG_WHO_AM_I = 0x75

ACCEL_SCALES = {
    2: (0x00, 16384.0),
    4: (0x08, 8192.0),
    8: (0x10, 4096.0),
    16: (0x18, 2048.0),
}

GYRO_SCALES = {
    250: (0x00, 131.0),
    500: (0x08, 65.5),
    1000: (0x10, 32.8),
    2000: (0x18, 16.4),
}


class Mpu6500Driver:
    """Direct SMBus2 driver for MPU-6500 (also compatible with MPU-6050/MPU-9250)."""

    def __init__(
        self,
        i2c_bus: int = 1,
        address: int = 0x68,
        sample_rate_hz: int = 50,
        accel_range_g: int = 16,
        gyro_range_dps: int = 500,
    ) -> None:
        self.i2c_bus = i2c_bus
        self.address = address
        self.sample_rate_hz = sample_rate_hz
        self._accel_cfg, self._accel_lsb_per_g = ACCEL_SCALES.get(accel_range_g, ACCEL_SCALES[16])
        self._gyro_cfg, self._gyro_lsb_per_dps = GYRO_SCALES.get(gyro_range_dps, GYRO_SCALES[500])
        self._lock = get_i2c_bus_lock(i2c_bus)
        self._bus = None

    def open(self) -> None:
        from smbus2 import SMBus

        self._bus = SMBus(self.i2c_bus)
        with self._lock:
            who_am_i = self._bus.read_byte_data(self.address, REG_WHO_AM_I)
            if who_am_i not in (0x70, 0x71, 0x68):
                logger.warning("Unexpected MPU WHO_AM_I=0x%02X (expected 0x70 for MPU-6500)", who_am_i)

            # Wake device & select PLL clock
            self._bus.write_byte_data(self.address, REG_PWR_MGMT_1, 0x01)
            time.sleep(0.05)

            # DLPF ~41 Hz for gyro and accel
            self._bus.write_byte_data(self.address, REG_CONFIG, 0x03)
            self._bus.write_byte_data(self.address, REG_ACCEL_CONFIG2, 0x03)

            # Sample rate divider: 1000Hz / (1 + div)
            div = max(0, min(255, int(1000 / max(1, self.sample_rate_hz)) - 1))
            self._bus.write_byte_data(self.address, REG_SMPLRT_DIV, div)

            # Ranges (+-16g, +-500 dps)
            self._bus.write_byte_data(self.address, REG_ACCEL_CONFIG, self._accel_cfg)
            self._bus.write_byte_data(self.address, REG_GYRO_CONFIG, self._gyro_cfg)

        logger.info(
            "MPU-6500 initialized on i2c-%d @ 0x%02X (WHO_AM_I=0x%02X, %d Hz)",
            self.i2c_bus,
            self.address,
            who_am_i,
            self.sample_rate_hz,
        )

    def close(self) -> None:
        if self._bus is not None:
            self._bus.close()
            self._bus = None

    def read(self) -> ImuSample:
        if self._bus is None:
            raise RuntimeError("MPU-6500 driver not opened")

        with self._lock:
            raw = bytes(self._bus.read_i2c_block_data(self.address, REG_ACCEL_XOUT_H, 14))

        ax, ay, az, _temp_raw, gx, gy, gz = struct.unpack(">hhhhhhh", raw)
        return ImuSample(
            timestamp=time.time(),
            ax_g=ax / self._accel_lsb_per_g,
            ay_g=ay / self._accel_lsb_per_g,
            az_g=az / self._accel_lsb_per_g,
            gx_dps=gx / self._gyro_lsb_per_dps,
            gy_dps=gy / self._gyro_lsb_per_dps,
            gz_dps=gz / self._gyro_lsb_per_dps,
        )
