"""VitalGuard Raspberry Pi Zero 2 W Main Runtime.

Run with real Raspberry Pi sensors:
    python -m firmware.main --config firmware/config.yaml

Run in full multi-sensor simulation mode (Windows / Linux / macOS — no hardware needed):
    python -m firmware.main --simulate --scenario NORMAL
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional

import yaml

from firmware.models import EcgChunk, ImuSample, PpgSample, TelemetrySnapshot, TempSample, ThresholdConfig
from firmware.processing.alert_engine import AlertEngine
from firmware.processing.ecg_processor import EcgProcessor
from firmware.processing.fall_detector import FallDetector
from firmware.sensors.simulator import MultiSensorSimulator, VALID_SCENARIOS
from firmware.transport.aws_iot_client import AwsIotClient
from firmware.transport.ble_server import BleGattServer
from firmware.transport.local_ws_server import LocalWebSocketServer
from firmware.transport.offline_buffer import OfflineBuffer

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("vitalguard")


def load_config(path: str) -> Dict[str, Any]:
    if not os.path.exists(path):
        logger.warning("Config file %s not found; using defaults.", path)
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


class VitalGuardRuntime:
    """Coordinates sensor acquisition, DSP, fall detection, alerts, BLE, WS, and AWS IoT."""

    def __init__(self, config: Dict[str, Any], simulate: bool = False, initial_scenario: str = "NORMAL") -> None:
        self.config = config
        self.simulate = simulate
        self.device_id = config.get("device_id", "vitalguard-pi-01")
        self.device_name = config.get("device_name", "VitalGuard-Pi")

        self.thresholds = ThresholdConfig.from_dict(config.get("thresholds", {}))

        ecg_cfg = config.get("sensors", {}).get("ads1115_ecg", {})
        imu_cfg = config.get("sensors", {}).get("mpu6500", {})
        self.ecg_sr_hz = int(ecg_cfg.get("sample_rate_hz", 250))
        self.imu_sr_hz = int(imu_cfg.get("sample_rate_hz", 50))
        notch_hz = float(ecg_cfg.get("mains_notch_hz", 50.0))

        self.ecg_processor = EcgProcessor(sample_rate_hz=self.ecg_sr_hz, mains_notch_hz=notch_hz)
        self.fall_detector = FallDetector(
            sample_rate_hz=self.imu_sr_hz,
            fall_g_threshold=self.thresholds.fall_g_threshold,
        )
        self.alert_engine = AlertEngine(device_id=self.device_id, thresholds=self.thresholds)

        # Simulator or hardware drivers
        self.simulator: Optional[MultiSensorSimulator] = None
        self._max30100 = None
        self._ads1115 = None
        self._mlx90614 = None
        self._mpu6500 = None

        if self.simulate:
            self.simulator = MultiSensorSimulator(
                ecg_sample_rate_hz=self.ecg_sr_hz,
                imu_sample_rate_hz=self.imu_sr_hz,
                inject_50hz_hum=True,
            )
            self.simulator.set_scenario(initial_scenario)
        else:
            self._init_hardware_drivers()

        # Transports
        buf_cfg = config.get("offline_buffer", {})
        self.offline_buffer = OfflineBuffer(
            db_path=buf_cfg.get("db_path", "offline_queue.db"),
            max_records=int(buf_cfg.get("max_records", 5000)),
        )

        tr_cfg = config.get("transport", {})
        ble_cfg = tr_cfg.get("ble", {})
        self.ble_enabled = bool(ble_cfg.get("enabled", False))
        self.ble_server = BleGattServer(
            device_name=self.device_name,
            service_uuid=ble_cfg.get("service_uuid", "12340000-1234-5678-1234-56789abcdef0"),
            vitals_uuid=ble_cfg.get("vitals_char_uuid", "12340001-1234-5678-1234-56789abcdef0"),
            ecg_uuid=ble_cfg.get("ecg_char_uuid", "12340002-1234-5678-1234-56789abcdef0"),
            alert_uuid=ble_cfg.get("alert_char_uuid", "12340003-1234-5678-1234-56789abcdef0"),
            config_uuid=ble_cfg.get("config_char_uuid", "12340004-1234-5678-1234-56789abcdef0"),
            on_config_write=self.apply_threshold_update,
            get_config_dict=lambda: self.thresholds.to_dict(),
        )

        ws_cfg = tr_cfg.get("local_ws", {})
        self.ws_enabled = bool(ws_cfg.get("enabled", True))
        self.ws_server = LocalWebSocketServer(
            host=ws_cfg.get("host", "0.0.0.0"),
            port=int(ws_cfg.get("port", 8765)),
            on_command=self.handle_control_command,
        )

        aws_cfg = tr_cfg.get("aws_iot", {})
        self.aws_enabled = bool(aws_cfg.get("enabled", False))
        self.aws_client = AwsIotClient(
            device_id=self.device_id,
            endpoint=aws_cfg.get("endpoint", ""),
            port=int(aws_cfg.get("port", 8883)),
            root_ca=aws_cfg.get("root_ca", "firmware/certs/AmazonRootCA1.pem"),
            cert_file=aws_cfg.get("cert_file", "firmware/certs/device.pem.crt"),
            private_key=aws_cfg.get("private_key", "firmware/certs/private.pem.key"),
            offline_buffer=self.offline_buffer,
            on_shadow_config=self.apply_threshold_update,
        )

        bridge_cfg = tr_cfg.get("cloud_bridge", {})
        self.cloud_bridge_enabled = bool(bridge_cfg.get("enabled", False))
        self.cloud_bridge_url = bridge_cfg.get("ingest_url", "")

        self._stop_event = asyncio.Event()
        self._hw_stop = threading.Event()
        self._hw_lock = threading.Lock()
        self._hw_ecg_queue: List[float] = []
        self._hw_leads_off = False
        self._hw_imu_queue: List[ImuSample] = []
        self._latest_ppg = PpgSample(timestamp=time.time(), bpm=0.0, spo2=0.0, finger_present=False)
        self._latest_temp = TempSample(timestamp=time.time(), object_c=None, ambient_c=None)

    def _init_hardware_drivers(self) -> None:
        from firmware.sensors.ads1115_ecg_driver import Ads1115EcgDriver
        from firmware.sensors.max30100_driver import Max30100Driver
        from firmware.sensors.mlx90614_driver import Mlx90614Driver
        from firmware.sensors.mpu6500_driver import Mpu6500Driver

        s_cfg = self.config.get("sensors", {})

        if s_cfg.get("max30100", {}).get("enabled", True):
            c = s_cfg.get("max30100", {})
            self._max30100 = Max30100Driver(
                i2c_bus=int(c.get("i2c_bus", 1)),
                address=int(c.get("address", 0x57)),
                finger_ir_threshold=int(c.get("finger_ir_threshold", 10000)),
                sample_rate_hz=int(c.get("sample_rate_hz", 100)),
            )
            self._max30100.open()

        if s_cfg.get("ads1115_ecg", {}).get("enabled", True):
            c = s_cfg.get("ads1115_ecg", {})
            self._ads1115 = Ads1115EcgDriver(
                i2c_bus=int(c.get("i2c_bus", 1)),
                address=int(c.get("address", 0x48)),
                channel=int(c.get("channel", 0)),
                sample_rate_hz=int(c.get("sample_rate_hz", 250)),
                pga_volts=float(c.get("pga_volts", 4.096)),
                baseline_volts=float(c.get("baseline_volts", 1.65)),
                lo_plus_gpio=int(c.get("lo_plus_gpio", 17)),
                lo_minus_gpio=int(c.get("lo_minus_gpio", 27)),
            )
            self._ads1115.open()

        if s_cfg.get("mlx90614", {}).get("enabled", True):
            c = s_cfg.get("mlx90614", {})
            self._mlx90614 = Mlx90614Driver(
                i2c_bus=int(c.get("i2c_bus", 3)),
                address=int(c.get("address", 0x5A)),
                skin_to_core_offset_c=float(c.get("skin_to_core_offset_c", 0.6)),
            )
            self._mlx90614.open()

        if s_cfg.get("mpu6500", {}).get("enabled", True):
            c = s_cfg.get("mpu6500", {})
            self._mpu6500 = Mpu6500Driver(
                i2c_bus=int(c.get("i2c_bus", 1)),
                address=int(c.get("address", 0x68)),
                sample_rate_hz=int(c.get("sample_rate_hz", 50)),
                accel_range_g=int(c.get("accel_range_g", 16)),
                gyro_range_dps=int(c.get("gyro_range_dps", 500)),
            )
            self._mpu6500.open()

    def _start_hardware_threads(self) -> List[threading.Thread]:
        threads: List[threading.Thread] = []

        if self._ads1115 is not None:
            def ecg_loop() -> None:
                period = 1.0 / float(self.ecg_sr_hz)
                next_t = time.monotonic()
                while not self._hw_stop.is_set():
                    try:
                        mv, lo = self._ads1115.read_sample_mv()
                        with self._hw_lock:
                            self._hw_ecg_queue.append(mv)
                            self._hw_leads_off = lo
                    except Exception as exc:
                        logger.debug("ADS1115 read error: %s", exc)
                    next_t += period
                    sleep_for = next_t - time.monotonic()
                    if sleep_for > 0:
                        time.sleep(sleep_for)
                    else:
                        next_t = time.monotonic()

            t = threading.Thread(target=ecg_loop, name="ecg-acq", daemon=True)
            t.start()
            threads.append(t)

        if self._mpu6500 is not None:
            def imu_loop() -> None:
                period = 1.0 / float(self.imu_sr_hz)
                next_t = time.monotonic()
                while not self._hw_stop.is_set():
                    try:
                        sample = self._mpu6500.read()
                        with self._hw_lock:
                            self._hw_imu_queue.append(sample)
                    except Exception as exc:
                        logger.debug("MPU-6500 read error: %s", exc)
                    next_t += period
                    sleep_for = next_t - time.monotonic()
                    if sleep_for > 0:
                        time.sleep(sleep_for)
                    else:
                        next_t = time.monotonic()

            t = threading.Thread(target=imu_loop, name="imu-acq", daemon=True)
            t.start()
            threads.append(t)

        if self._max30100 is not None:
            def ppg_loop() -> None:
                while not self._hw_stop.is_set():
                    try:
                        self._max30100.read_fifo_raw()
                        self._latest_ppg = self._max30100.compute_vitals()
                    except Exception as exc:
                        logger.debug("MAX30100 read error: %s", exc)
                    time.sleep(0.05)

            t = threading.Thread(target=ppg_loop, name="ppg-acq", daemon=True)
            t.start()
            threads.append(t)

        if self._mlx90614 is not None:
            def temp_loop() -> None:
                while not self._hw_stop.is_set():
                    try:
                        self._latest_temp = self._mlx90614.read(
                            offset_override_c=self.thresholds.temp_calibration_offset_c
                        )
                    except Exception as exc:
                        logger.debug("MLX90614 read error: %s", exc)
                    time.sleep(1.0)

            t = threading.Thread(target=temp_loop, name="temp-acq", daemon=True)
            t.start()
            threads.append(t)

        return threads

    def apply_threshold_update(self, incoming: Dict[str, Any]) -> None:
        merged = self.thresholds.to_dict()
        merged.update(incoming)
        self.thresholds = ThresholdConfig.from_dict(merged)
        self.alert_engine.update_thresholds(self.thresholds)
        self.fall_detector.set_threshold(self.thresholds.fall_g_threshold)
        if self.aws_client.connected:
            self.aws_client.report_shadow_config(self.thresholds.to_dict())
        logger.info("Updated personalized thresholds: %s", self.thresholds.to_dict())

    def handle_control_command(self, msg: Dict[str, Any]) -> Dict[str, Any]:
        cmd = msg.get("command")
        if cmd == "set_scenario" and self.simulator is not None:
            scenario = self.simulator.set_scenario(str(msg.get("scenario", "NORMAL")))
            if scenario != "FALL":
                self.fall_detector.reset_fall()
            logger.info("Simulator scenario switched to: %s", scenario)
            return {"status": "ok", "scenario": scenario}

        if cmd == "update_config":
            cfg = msg.get("config", {})
            self.apply_threshold_update(cfg)
            return {"status": "ok", "config": self.thresholds.to_dict()}

        if cmd == "reset_fall":
            self.fall_detector.reset_fall()
            return {"status": "ok", "fallReset": True}

        if cmd == "get_status":
            return {
                "deviceId": self.device_id,
                "simulate": self.simulate,
                "scenario": self.simulator.scenario if self.simulator else "LIVE",
                "validScenarios": list(VALID_SCENARIOS),
                "config": self.thresholds.to_dict(),
            }

        return {"status": "ignored", "command": cmd}

    def _post_cloud_bridge(self, event_type: str, payload: Dict[str, Any]) -> None:
        if not self.cloud_bridge_enabled or not self.cloud_bridge_url:
            return

        def _send() -> None:
            try:
                body = json.dumps({"type": event_type, "data": payload}).encode("utf-8")
                req = urllib.request.Request(
                    self.cloud_bridge_url,
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=1.5):
                    pass
            except Exception:
                pass

        threading.Thread(target=_send, daemon=True).start()

    async def run(self) -> None:
        if self.ws_enabled:
            await self.ws_server.start()
        if self.ble_enabled:
            await self.ble_server.start()
        if self.aws_enabled:
            self.aws_client.start()

        hw_threads = [] if self.simulate else self._start_hardware_threads()

        logger.info(
            "VitalGuard runtime started (mode=%s, deviceId=%s)",
            f"SIMULATE:{self.simulator.scenario}" if self.simulator else "HARDWARE",
            self.device_id,
        )

        # Tick every 200 ms (5 Hz ECG batching -> 50 ECG samples & 10 IMU samples per tick; 1 Hz telemetry)
        tick_period_s = 0.2
        ticks_per_telemetry = 5
        tick_count = 0
        last_fall_status = None

        try:
            while not self._stop_event.is_set():
                t0 = time.monotonic()
                tick_count += 1

                # 1. Acquire ECG & IMU batches
                if self.simulator is not None:
                    raw_ecg, leads_off = self.simulator.next_ecg_batch(int(self.ecg_sr_hz * tick_period_s))
                    imu_batch = self.simulator.next_imu_batch(int(self.imu_sr_hz * tick_period_s))
                else:
                    with self._hw_lock:
                        raw_ecg = self._hw_ecg_queue[:]
                        self._hw_ecg_queue.clear()
                        leads_off = self._hw_leads_off
                        imu_batch = self._hw_imu_queue[:]
                        self._hw_imu_queue.clear()

                # 2. Process ECG (bandpass + 50 Hz notch + R-peak)
                filtered_ecg, r_peaks = self.ecg_processor.process_batch(raw_ecg, leads_off=leads_off)

                # 3. Process IMU samples through FallDetector FSM
                for imu_sample in imu_batch:
                    last_fall_status = self.fall_detector.update(imu_sample)

                # 4. Publish ECG stream chunk (5 Hz -> smooth live trace)
                if filtered_ecg:
                    ecg_chunk = EcgChunk(
                        device_id=self.device_id,
                        timestamp=time.time(),
                        sample_rate_hz=self.ecg_sr_hz,
                        leads_off=leads_off,
                        samples_mv=filtered_ecg,
                        r_peak_indices=r_peaks,
                    )
                    ecg_dict = ecg_chunk.to_dict()
                    await self.ws_server.broadcast("ecg", ecg_dict)
                    self.ble_server.publish_ecg(self.ecg_sr_hz, leads_off, filtered_ecg)
                    if self.aws_enabled:
                        self.aws_client.publish_ecg(ecg_dict)
                    self._post_cloud_bridge("ecg", ecg_dict)

                # 5. Once per second, assemble & publish scalar TelemetrySnapshot + Alerts
                if tick_count % ticks_per_telemetry == 0:
                    if self.simulator is not None:
                        ppg = self.simulator.next_ppg_sample()
                        temp = self.simulator.next_temp_sample(
                            offset_c=self.thresholds.temp_calibration_offset_c - 0.6
                        )
                    else:
                        ppg = self._latest_ppg
                        temp = self._latest_temp

                    bpm_ppg = ppg.bpm
                    bpm_ecg = self.ecg_processor.bpm_ecg if not leads_off else 0.0

                    # Fuse ECG + PPG heart rate (prefer ECG when clean, fallback to PPG)
                    if bpm_ecg > 0 and bpm_ppg > 0:
                        bpm = round(0.6 * bpm_ecg + 0.4 * bpm_ppg, 1)
                    elif bpm_ecg > 0:
                        bpm = bpm_ecg
                    else:
                        bpm = bpm_ppg

                    posture = last_fall_status.posture if last_fall_status else "UPRIGHT"
                    activity = last_fall_status.activity_level if last_fall_status else 0.0
                    motion_artifact = last_fall_status.motion_artifact if last_fall_status else False
                    fall_detected = last_fall_status.fall_detected if last_fall_status else False

                    active_alerts, new_events, anaphylaxis = self.alert_engine.evaluate(
                        bpm=bpm,
                        spo2=ppg.spo2,
                        temp_body_c=temp.object_c,
                        fall_detected=fall_detected,
                        leads_off=leads_off,
                        motion_artifact=motion_artifact,
                    )

                    snapshot = TelemetrySnapshot(
                        device_id=self.device_id,
                        timestamp=time.time(),
                        bpm=bpm,
                        bpm_ppg=bpm_ppg,
                        bpm_ecg=bpm_ecg,
                        spo2=ppg.spo2,
                        hrv_rmssd=self.ecg_processor.hrv_rmssd_ms if not leads_off else 0.0,
                        temp_body_c=temp.object_c,
                        temp_ambient_c=temp.ambient_c,
                        posture=posture,
                        activity_level=activity,
                        motion_artifact=motion_artifact,
                        leads_off=leads_off,
                        finger_present=ppg.finger_present,
                        fall_detected=fall_detected,
                        anaphylaxis_alert=anaphylaxis,
                        alerts=active_alerts,
                        scenario=self.simulator.scenario if self.simulator else "LIVE",
                    )

                    snap_dict = snapshot.to_dict()
                    logger.info(
                        "[%s] BPM=%.1f (PPG=%.1f/ECG=%.1f) | SpO2=%.1f%% | Temp=%s°C | Posture=%s | Alerts=%s",
                        snapshot.scenario,
                        snapshot.bpm,
                        snapshot.bpm_ppg,
                        snapshot.bpm_ecg,
                        snapshot.spo2,
                        f"{snapshot.temp_body_c:.1f}" if snapshot.temp_body_c is not None else "--",
                        snapshot.posture,
                        ",".join(snapshot.alerts) or "NONE",
                    )

                    await self.ws_server.broadcast("telemetry", snap_dict)
                    self.ble_server.publish_vitals(snap_dict)
                    if self.aws_enabled:
                        self.aws_client.publish_telemetry(snap_dict)
                    self._post_cloud_bridge("telemetry", snap_dict)

                    for ev in new_events:
                        ev_dict = ev.to_dict()
                        logger.warning("ALERT [%s/%s]: %s", ev.severity, ev.alert_type, ev.message)
                        await self.ws_server.broadcast("alert", ev_dict)
                        self.ble_server.publish_alert(ev_dict)
                        if self.aws_enabled:
                            self.aws_client.publish_alert(ev_dict)
                        self._post_cloud_bridge("alert", ev_dict)

                elapsed = time.monotonic() - t0
                await asyncio.sleep(max(0.005, tick_period_s - elapsed))

        finally:
            self._hw_stop.set()
            for t in hw_threads:
                t.join(timeout=1.0)
            for drv in (self._max30100, self._ads1115, self._mlx90614, self._mpu6500):
                if drv is not None:
                    drv.close()
            await self.ble_server.stop()
            await self.ws_server.stop()
            self.aws_client.stop()
            self.offline_buffer.close()
            logger.info("VitalGuard runtime shut down cleanly.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="VitalGuard Raspberry Pi Multi-Sensor Firmware")
    parser.add_argument(
        "--config",
        default=os.path.join(os.path.dirname(__file__), "config.yaml"),
        help="Path to YAML configuration file",
    )
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="Run with realistic multi-sensor physiological simulator (no Pi hardware required)",
    )
    parser.add_argument(
        "--scenario",
        default="NORMAL",
        choices=list(VALID_SCENARIOS),
        help="Initial simulator scenario",
    )
    parser.add_argument("--ws-port", type=int, default=None, help="Override local WebSocket port")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cfg = load_config(args.config)
    if args.ws_port is not None:
        cfg.setdefault("transport", {}).setdefault("local_ws", {})["port"] = args.ws_port

    runtime = VitalGuardRuntime(cfg, simulate=args.simulate, initial_scenario=args.scenario)
    try:
        asyncio.run(runtime.run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
