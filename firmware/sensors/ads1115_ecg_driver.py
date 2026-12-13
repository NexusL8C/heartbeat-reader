"""ADS1115 (I2C 0x48) + AD8232 ECG front-end driver with LO+/LO- GPIO lead-off detection."""

from __future__ import annotations

import logging
from typing import Tuple

from firmware.sensors.i2c_lock import get_i2c_bus_lock

logger = logging.getLogger(__name__)

# ADS1115 registers
REG_CONVERSION = 0x00
REG_CONFIG = 0x01

# Single-ended channel MUX bits (bits 14:12)
CHANNEL_MUX = {
    0: 0b100 << 12,  # AIN0 vs GND
    1: 0b101 << 12,  # AIN1 vs GND
    2: 0b110 << 12,  # AIN2 vs GND
    3: 0b111 << 12,  # AIN3 vs GND
}

# PGA gain settings (bits 11:9) -> (bits, full_scale_volts)
PGA_CONFIG = {
    6.144: (0b000 << 9, 6.144),
    4.096: (0b001 << 9, 4.096),
    2.048: (0b010 << 9, 2.048),
}

# Data rate bits (bits 7:5)
DATA_RATE_BITS = {
    128: 0b100 << 5,
    250: 0b101 << 5,
    475: 0b110 << 5,
    860: 0b111 << 5,
}

# AD8232 datasheet nominal total gain is ~1100 V/V -> 1.1 V output ≈ 1.0 mV cardiac signal
AD8232_NOMINAL_GAIN_V_PER_MV = 1.1


class Ads1115EcgDriver:
    """Reads continuous 16-bit ECG samples from ADS1115 and checks AD8232 LO+/LO- pins."""

    def __init__(
        self,
        i2c_bus: int = 1,
        address: int = 0x48,
        channel: int = 0,
        sample_rate_hz: int = 250,
        pga_volts: float = 4.096,
        baseline_volts: float = 1.65,
        lo_plus_gpio: int = 17,
        lo_minus_gpio: int = 27,
    ) -> None:
        self.i2c_bus = i2c_bus
        self.address = address
        self.channel = channel
        self.sample_rate_hz = sample_rate_hz
        self.pga_volts = pga_volts
        self.baseline_volts = baseline_volts
        self.lo_plus_gpio = lo_plus_gpio
        self.lo_minus_gpio = lo_minus_gpio
        self._lock = get_i2c_bus_lock(i2c_bus)
        self._bus = None
        self._lo_plus = None
        self._lo_minus = None

    def open(self) -> None:
        from smbus2 import SMBus

        self._bus = SMBus(self.i2c_bus)
        mux = CHANNEL_MUX.get(self.channel, CHANNEL_MUX[0])
        pga_bits, self.pga_volts = PGA_CONFIG.get(self.pga_volts, PGA_CONFIG[4.096])
        dr_bits = DATA_RATE_BITS.get(self.sample_rate_hz, DATA_RATE_BITS[250])

        # MODE=0 (continuous conversion), COMP_QUE=11 (disable comparator)
        config_word = mux | pga_bits | dr_bits | 0x0003
        msb = (config_word >> 8) & 0xFF
        lsb = config_word & 0xFF

        with self._lock:
            self._bus.write_i2c_block_data(self.address, REG_CONFIG, [msb, lsb])

        # Setup GPIO inputs for AD8232 LO+ and LO-
        try:
            from gpiozero import DigitalInputDevice

            self._lo_plus = DigitalInputDevice(self.lo_plus_gpio, pull_up=False)
            self._lo_minus = DigitalInputDevice(self.lo_minus_gpio, pull_up=False)
        except Exception as exc:
            logger.warning("GPIO lead-off detection unavailable (%s); defaulting leads_off=False", exc)
            self._lo_plus = None
            self._lo_minus = None

        logger.info(
            "ADS1115+AD8232 initialized on i2c-%d @ 0x%02X (ch=A%d, %d SPS, LO+=GPIO%d, LO-=GPIO%d)",
            self.i2c_bus,
            self.address,
            self.channel,
            self.sample_rate_hz,
            self.lo_plus_gpio,
            self.lo_minus_gpio,
        )

    def close(self) -> None:
        if self._lo_plus is not None:
            self._lo_plus.close()
            self._lo_plus = None
        if self._lo_minus is not None:
            self._lo_minus.close()
            self._lo_minus = None
        if self._bus is not None:
            self._bus.close()
            self._bus = None

    def read_leads_off(self) -> bool:
        if self._lo_plus is None or self._lo_minus is None:
            return False
        return bool(self._lo_plus.is_active or self._lo_minus.is_active)

    def read_sample_mv(self) -> Tuple[float, bool]:
        """Returns (ecg_millivolts, leads_off)."""
        if self._bus is None:
            raise RuntimeError("ADS1115 driver not opened")

        leads_off = self.read_leads_off()
        if leads_off:
            return 0.0, True

        with self._lock:
            raw = self._bus.read_i2c_block_data(self.address, REG_CONVERSION, 2)

        value = (raw[0] << 8) | raw[1]
        if value & 0x8000:
            value -= 0x10000

        volts = value * (self.pga_volts / 32768.0)
        ecg_mv = (volts - self.baseline_volts) / AD8232_NOMINAL_GAIN_V_PER_MV
        return ecg_mv, False
