"""BLE GATT Peripheral Server for Raspberry Pi Zero 2 W (BlueZ via bless).

Exposes 4 characteristics under custom VitalGuard Service UUID:
- Vitals Notify (UTF-8 JSON @ 1 Hz)
- ECG Waveform Stream Notify (compact binary int16 microvolts @ 10 Hz)
- Alert Notify/Indicate (UTF-8 JSON on event)
- Config Read/Write (UTF-8 JSON personalized thresholds & calibration)
"""

from __future__ import annotations

import json
import logging
import struct
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

DEFAULT_SERVICE_UUID = "12340000-1234-5678-1234-56789abcdef0"
DEFAULT_VITALS_UUID = "12340001-1234-5678-1234-56789abcdef0"
DEFAULT_ECG_UUID = "12340002-1234-5678-1234-56789abcdef0"
DEFAULT_ALERT_UUID = "12340003-1234-5678-1234-56789abcdef0"
DEFAULT_CONFIG_UUID = "12340004-1234-5678-1234-56789abcdef0"


def pack_ecg_packet(seq: int, sample_rate_hz: int, leads_off: bool, samples_mv: List[float]) -> bytes:
    """Packs an ECG frame into compact little-endian binary for low-overhead BLE Notify.

    Header (5 bytes):
      - seq: uint16 LE
      - sample_rate_hz: uint16 LE
      - flags: uint8 (bit 0 = leads_off)
    Payload (2 * N bytes):
      - N x int16 LE microvolts (1 uV resolution, covers +-32.7 mV)
    """
    flags = 0x01 if leads_off else 0x00
    header = struct.pack("<HHB", seq & 0xFFFF, sample_rate_hz & 0xFFFF, flags)
    clamped = [max(-32768, min(32767, int(round(v * 1000.0)))) for v in samples_mv]
    body = struct.pack(f"<{len(clamped)}h", *clamped) if clamped else b""
    return header + body


def unpack_ecg_packet(payload: bytes) -> Tuple[int, int, bool, List[float]]:
    """Unpacks binary ECG BLE frame back into (seq, sample_rate_hz, leads_off, samples_mv)."""
    if len(payload) < 5:
        raise ValueError(f"ECG BLE packet too short ({len(payload)} bytes)")
    seq, sample_rate_hz, flags = struct.unpack("<HHB", payload[:5])
    leads_off = bool(flags & 0x01)
    sample_bytes = payload[5:]
    count = len(sample_bytes) // 2
    if count == 0:
        return seq, sample_rate_hz, leads_off, []
    uv_vals = struct.unpack(f"<{count}h", sample_bytes[: count * 2])
    return seq, sample_rate_hz, leads_off, [v / 1000.0 for v in uv_vals]


class BleGattServer:
    """Async BLE GATT peripheral powered by `bless` (Linux/BlueZ, Windows, macOS)."""

    def __init__(
        self,
        device_name: str = "VitalGuard-Pi",
        service_uuid: str = DEFAULT_SERVICE_UUID,
        vitals_uuid: str = DEFAULT_VITALS_UUID,
        ecg_uuid: str = DEFAULT_ECG_UUID,
        alert_uuid: str = DEFAULT_ALERT_UUID,
        config_uuid: str = DEFAULT_CONFIG_UUID,
        on_config_write: Optional[Callable[[Dict[str, Any]], None]] = None,
        get_config_dict: Optional[Callable[[], Dict[str, Any]]] = None,
    ) -> None:
        self.device_name = device_name
        self.service_uuid = service_uuid
        self.vitals_uuid = vitals_uuid
        self.ecg_uuid = ecg_uuid
        self.alert_uuid = alert_uuid
        self.config_uuid = config_uuid
        self._on_config_write = on_config_write
        self._get_config_dict = get_config_dict

        self._server = None
        self._started = False
        self._ecg_seq = 0
        self._latest_vitals_bytes = b"{}"
        self._latest_alert_bytes = b"{}"

    async def start(self) -> bool:
        try:
            from bless import (
                BlessGATTCharacteristic,
                BlessServer,
                GATTAttributePermissions,
                GATTCharacteristicProperties,
            )
        except ImportError:
            logger.warning("`bless` package not installed — BLE peripheral disabled.")
            return False

        try:
            server = BlessServer(name=self.device_name)

            def read_request(characteristic: BlessGATTCharacteristic, **kwargs: Any) -> bytearray:
                uid = str(characteristic.uuid).lower()
                if uid == self.vitals_uuid.lower():
                    return bytearray(self._latest_vitals_bytes)
                if uid == self.alert_uuid.lower():
                    return bytearray(self._latest_alert_bytes)
                if uid == self.config_uuid.lower() and self._get_config_dict:
                    return bytearray(json.dumps(self._get_config_dict()).encode("utf-8"))
                return bytearray(b"{}")

            def write_request(characteristic: BlessGATTCharacteristic, value: Any, **kwargs: Any) -> None:
                uid = str(characteristic.uuid).lower()
                if uid == self.config_uuid.lower():
                    try:
                        decoded = json.loads(bytes(value).decode("utf-8"))
                        logger.info("BLE config write received: %s", decoded)
                        if self._on_config_write:
                            self._on_config_write(decoded)
                    except Exception as exc:
                        logger.error("Invalid BLE config JSON payload: %s", exc)

            server.read_request_func = read_request
            server.write_request_func = write_request

            await server.add_new_service(self.service_uuid)

            notify_read = GATTCharacteristicProperties.read | GATTCharacteristicProperties.notify
            notify_only = GATTCharacteristicProperties.notify
            read_write = (
                GATTCharacteristicProperties.read
                | GATTCharacteristicProperties.write
                | GATTCharacteristicProperties.write_without_response
            )
            perm_r = GATTAttributePermissions.readable
            perm_rw = GATTAttributePermissions.readable | GATTAttributePermissions.writeable

            await server.add_new_characteristic(self.service_uuid, self.vitals_uuid, notify_read, None, perm_r)
            await server.add_new_characteristic(self.service_uuid, self.ecg_uuid, notify_only, None, perm_r)
            await server.add_new_characteristic(self.service_uuid, self.alert_uuid, notify_read, None, perm_r)
            await server.add_new_characteristic(self.service_uuid, self.config_uuid, read_write, None, perm_rw)

            await server.start()
            self._server = server
            self._started = True
            logger.info("BLE GATT Peripheral advertising as '%s' (service %s)", self.device_name, self.service_uuid)
            return True
        except Exception as exc:
            logger.warning("Could not start BLE peripheral (%s); continuing without BLE.", exc)
            self._started = False
            return False

    async def stop(self) -> None:
        if self._server is not None and self._started:
            try:
                await self._server.stop()
            except Exception:
                pass
        self._started = False
        self._server = None

    def publish_vitals(self, vitals_dict: Dict[str, Any]) -> None:
        self._latest_vitals_bytes = json.dumps(vitals_dict, separators=(",", ":")).encode("utf-8")
        if not self._started or self._server is None:
            return
        try:
            char = self._server.get_characteristic(self.vitals_uuid)
            if char is not None:
                char.value = bytearray(self._latest_vitals_bytes)
                self._server.update_value(self.service_uuid, self.vitals_uuid)
        except Exception as exc:
            logger.debug("BLE vitals notify skipped: %s", exc)

    def publish_ecg(self, sample_rate_hz: int, leads_off: bool, samples_mv: List[float]) -> None:
        if not self._started or self._server is None:
            return
        # Chunk into 25-sample packets (55 bytes each) for reliable BLE MTU delivery
        chunk_size = 25
        for i in range(0, len(samples_mv), chunk_size):
            packet = pack_ecg_packet(
                self._ecg_seq, sample_rate_hz, leads_off, samples_mv[i : i + chunk_size]
            )
            self._ecg_seq = (self._ecg_seq + 1) & 0xFFFF
            try:
                char = self._server.get_characteristic(self.ecg_uuid)
                if char is not None:
                    char.value = bytearray(packet)
                    self._server.update_value(self.service_uuid, self.ecg_uuid)
            except Exception as exc:
                logger.debug("BLE ECG notify skipped: %s", exc)
                break

    def publish_alert(self, alert_dict: Dict[str, Any]) -> None:
        self._latest_alert_bytes = json.dumps(alert_dict, separators=(",", ":")).encode("utf-8")
        if not self._started or self._server is None:
            return
        try:
            char = self._server.get_characteristic(self.alert_uuid)
            if char is not None:
                char.value = bytearray(self._latest_alert_bytes)
                self._server.update_value(self.service_uuid, self.alert_uuid)
        except Exception as exc:
            logger.debug("BLE alert notify skipped: %s", exc)
