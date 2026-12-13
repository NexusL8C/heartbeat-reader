"""Unit tests for VitalGuard DSP, fall detection, alert engine, PPG, BLE packing & buffer."""

from __future__ import annotations

import math
import os
import tempfile

from firmware.models import ThresholdConfig
from firmware.processing.alert_engine import AlertEngine
from firmware.processing.ecg_processor import BiquadFilter, EcgProcessor
from firmware.processing.fall_detector import FallDetector
from firmware.sensors.max30100_driver import calculate_ppg_vitals
from firmware.sensors.simulator import MultiSensorSimulator
from firmware.transport.ble_server import pack_ecg_packet, unpack_ecg_packet
from firmware.transport.offline_buffer import OfflineBuffer


def test_50hz_notch_filter_rejects_mains_hum() -> None:
    fs = 250.0
    notch = BiquadFilter.notch(50.0, fs, q=20.0)
    # Run 3 seconds of pure 50 Hz sine wave and measure settled steady-state RMS
    out_50 = [notch.step(math.sin(2.0 * math.pi * 50.0 * n / fs)) for n in range(int(3 * fs))]
    settled_rms_50 = math.sqrt(sum(v * v for v in out_50[-250:]) / 250.0)

    notch_pass = BiquadFilter.notch(50.0, fs, q=20.0)
    out_5 = [notch_pass.step(math.sin(2.0 * math.pi * 5.0 * n / fs)) for n in range(int(3 * fs))]
    settled_rms_5 = math.sqrt(sum(v * v for v in out_5[-250:]) / 250.0)

    # 50 Hz must be attenuated by > 25 dB (RMS ratio < 0.05) while 5 Hz passes intact (> 0.65 RMS)
    assert settled_rms_50 < 0.05, f"50 Hz not attenuated enough: rms={settled_rms_50}"
    assert settled_rms_5 > 0.65, f"5 Hz ECG band overly attenuated: rms={settled_rms_5}"


def test_ecg_processor_tracks_bpm_across_scenarios() -> None:
    for scenario, expected_bpm in (("NORMAL", 74.0), ("ANAPHYLAXIS", 138.0), ("BRADYCARDIA", 43.0)):
        sim = MultiSensorSimulator(ecg_sample_rate_hz=250, inject_50hz_hum=True, seed=42)
        sim.set_scenario(scenario)
        proc = EcgProcessor(sample_rate_hz=250, mains_notch_hz=50.0)

        # Feed 12 seconds in 200 ms batches
        for _ in range(60):
            raw, lo = sim.next_ecg_batch(50)
            proc.process_batch(raw, leads_off=lo)

        assert abs(proc.bpm_ecg - expected_bpm) <= 4.5, (
            f"Scenario {scenario}: expected ~{expected_bpm} BPM, got {proc.bpm_ecg}"
        )


def test_ecg_processor_resets_on_leads_off() -> None:
    sim = MultiSensorSimulator(ecg_sample_rate_hz=250, seed=7)
    proc = EcgProcessor(sample_rate_hz=250)
    for _ in range(40):
        raw, _ = sim.next_ecg_batch(50)
        proc.process_batch(raw, leads_off=False)
    assert proc.bpm_ecg > 50

    out, peaks = proc.process_batch([0.0] * 50, leads_off=True)
    assert all(v == 0.0 for v in out)
    assert peaks == []
    assert proc.bpm_ecg == 0.0


def test_ppg_timestamped_bpm_and_finger_detection() -> None:
    fs = 100.0
    n = 400  # 4 seconds
    target_bpm = 75.0
    ts = [i / fs for i in range(n)]
    ir = [int(45000 + 1200 * math.sin(2.0 * math.pi * (target_bpm / 60.0) * t)) for t in ts]
    red = [int(42000 + 500 * math.sin(2.0 * math.pi * (target_bpm / 60.0) * t)) for t in ts]

    bpm, spo2, finger = calculate_ppg_vitals(ir, red, ts)
    assert finger is True
    assert abs(bpm - target_bpm) <= 2.5
    assert 92.0 <= spo2 <= 100.0

    # No finger placed -> low IR baseline
    bpm0, spo20, finger0 = calculate_ppg_vitals([1200] * n, [1100] * n, ts)
    assert finger0 is False
    assert bpm0 == 0.0 and spo20 == 0.0


def test_fall_detector_confirms_real_fall_and_ignores_exercise() -> None:
    # 1. Exercise jogging must NOT trigger false fall
    sim_ex = MultiSensorSimulator(imu_sample_rate_hz=50, seed=11)
    sim_ex.set_scenario("EXERCISE")
    det_ex = FallDetector(sample_rate_hz=50, fall_g_threshold=2.5)
    status = None
    for _ in range(30):  # 6 seconds
        for s in sim_ex.next_imu_batch(10):
            status = det_ex.update(s)
    assert status is not None
    assert status.fall_detected is False
    assert status.posture == "ACTIVE"

    # 2. Real 3-stage fall sequence MUST trigger FALL_DETECTED
    sim_fall = MultiSensorSimulator(imu_sample_rate_hz=50, seed=12)
    sim_fall.set_scenario("FALL")
    det_fall = FallDetector(sample_rate_hz=50, fall_g_threshold=2.5, immobility_confirm_s=1.8)
    confirmed = False
    t_sim = 1000.0
    for _ in range(30):  # 6 seconds of deterministic timestamps
        for s in sim_fall.next_imu_batch(10):
            s.timestamp = t_sim
            t_sim += 0.02
            st = det_fall.update(s)
            if st.fall_detected:
                confirmed = True
    assert confirmed is True

    det_fall.reset_fall()
    assert det_fall._fall_confirmed is False


def test_alert_engine_rules_and_cooldown() -> None:
    cfg = ThresholdConfig(min_bpm=50, max_bpm=120, min_spo2=92.0, high_temp_c=38.0)
    engine = AlertEngine(device_id="test-pi", thresholds=cfg, cooldown_seconds=10.0)

    # Anaphylaxis combo
    active, events, anaph = engine.evaluate(
        bpm=136.0, spo2=88.5, temp_body_c=36.6, fall_detected=False, leads_off=False, motion_artifact=False, now=100.0
    )
    assert anaph is True
    assert "ANAPHYLAXIS" in active
    assert any(e.alert_type == "ANAPHYLAXIS" and e.severity == "CRITICAL" for e in events)

    # Cooldown prevents duplicate event 2 seconds later
    active2, events2, _ = engine.evaluate(
        bpm=138.0, spo2=88.0, temp_body_c=36.6, fall_detected=False, leads_off=False, motion_artifact=False, now=102.0
    )
    assert "ANAPHYLAXIS" in active2
    assert events2 == []

    # Fever + leads off trigger independently
    active3, events3, anaph3 = engine.evaluate(
        bpm=85.0, spo2=98.0, temp_body_c=39.2, fall_detected=False, leads_off=True, motion_artifact=False, now=105.0
    )
    assert anaph3 is False
    assert "FEVER" in active3 and "LEADS_OFF" in active3
    types3 = {e.alert_type for e in events3}
    assert types3 == {"FEVER", "LEADS_OFF"}


def test_ble_ecg_packet_roundtrip() -> None:
    samples = [0.0, 0.145, -0.281, 1.349, -0.052, 0.301]
    raw = pack_ecg_packet(seq=42, sample_rate_hz=250, leads_off=False, samples_mv=samples)
    assert len(raw) == 5 + 2 * len(samples)
    seq, sr, lo, unpacked = unpack_ecg_packet(raw)
    assert seq == 42 and sr == 250 and lo is False
    for a, b in zip(samples, unpacked):
        assert abs(a - b) <= 0.001


def test_offline_buffer_fifo_and_ring_limit() -> None:
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        buf = OfflineBuffer(db_path=path, max_records=3)
        for i in range(5):
            buf.enqueue("vitals/pi/telemetry", {"seq": i})
        assert buf.count() == 3
        rows = buf.peek_batch(limit=10)
        assert [r[2]["seq"] for r in rows] == [2, 3, 4]
        buf.delete_ids([rows[0][0], rows[1][0]])
        assert buf.count() == 1
        buf.close()
    finally:
        if os.path.exists(path):
            os.remove(path)
