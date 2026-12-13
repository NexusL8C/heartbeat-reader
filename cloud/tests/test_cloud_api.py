"""Automated API & WebSocket tests for the VitalGuard AWS cloud mirror and SAM template."""

from __future__ import annotations

import os
import tempfile

from fastapi.testclient import TestClient

# Point local_dev_server to an isolated temporary SQLite DB before importing app
_fd, _tmp_db = tempfile.mkstemp(suffix=".db")
os.close(_fd)
os.environ["VITALGUARD_LOCAL_DB"] = _tmp_db

from cloud.local_dev_server import app  # noqa: E402

client = TestClient(app)


def test_health_and_seeded_demo_user() -> None:
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    prof = client.get("/profile").json()
    assert prof["fullName"] == "Alex Popescu"
    assert "Peanuts" in prof["allergies"]

    meas = client.get("/measurements").json()["items"]
    assert len(meas) >= 2


def test_profile_and_thresholds_roundtrip() -> None:
    updated_profile = {
        "fullName": "Paul Ionescu",
        "dateOfBirth": "2003-04-10",
        "sex": "male",
        "bloodType": "A+",
        "allergies": ["Shellfish"],
        "emergencyContacts": [{"name": "112", "phone": "112", "relation": "Emergency"}],
    }
    r = client.put("/profile", json=updated_profile, headers={"X-User-Id": "test-u1"})
    assert r.status_code == 200
    assert client.get("/profile", headers={"X-User-Id": "test-u1"}).json()["fullName"] == "Paul Ionescu"

    thresholds = {"minBpm": 48, "maxBpm": 130, "minSpo2": 93, "highTempC": 37.8, "fallGThreshold": 2.7}
    r2 = client.put("/thresholds", json=thresholds, headers={"X-User-Id": "test-u1"})
    assert r2.status_code == 200
    assert client.get("/thresholds", headers={"X-User-Id": "test-u1"}).json()["maxBpm"] == 130


def test_body_measurements_crud() -> None:
    hdrs = {"X-User-Id": "test-u2"}
    entry = {
        "measuredAt": "2026-12-12T18:30:00Z",
        "heightCm": 180,
        "weightKg": 76.5,
        "waistCm": 83,
        "neckCm": 39,
        "chestCm": 100,
        "hipCm": 97,
        "restingHr": 64,
    }
    post_r = client.post("/measurements", json=entry, headers=hdrs)
    assert post_r.status_code == 201
    items = client.get("/measurements", headers=hdrs).json()["items"]
    assert len(items) == 1
    assert items[0]["weightKg"] == 76.5

    del_r = client.delete(f"/measurements/{entry['measuredAt']}", headers=hdrs)
    assert del_r.status_code == 200
    assert client.get("/measurements", headers=hdrs).json()["items"] == []


def test_sessions_and_ecg_storage() -> None:
    hdrs = {"X-User-Id": "test-u3"}
    payload = {
        "durationSec": 60,
        "avgBpm": 76.2,
        "minSpo2": 97.4,
        "maxTempC": 36.7,
        "alertCount": 0,
        "ecgSamplesMv": [0.01, 0.12, 1.31, -0.24, 0.28],
    }
    created = client.post("/sessions", json=payload, headers=hdrs)
    assert created.status_code == 201
    sid = created.json()["sessionId"]
    assert created.json()["ecgSampleCount"] == 5

    listing = client.get("/sessions", headers=hdrs).json()["items"]
    assert any(s["sessionId"] == sid for s in listing)

    detail = client.get(f"/sessions/{sid}", headers=hdrs).json()
    assert detail["ecgSamplesMv"] == [0.01, 0.12, 1.31, -0.24, 0.28]


def test_ble_gateway_batch_ingest_and_alert_ack() -> None:
    hdrs = {"X-User-Id": "test-u4"}
    r = client.post(
        "/telemetry/batch",
        headers=hdrs,
        json={
            "telemetry": [{"bpm": 135, "spo2": 89, "tempBodyC": 36.6, "timestamp": 1765567200}],
            "alerts": [
                {
                    "type": "ANAPHYLAXIS",
                    "severity": "CRITICAL",
                    "message": "Simulated shock",
                    "timestamp": 1765567200,
                }
            ],
        },
    )
    assert r.status_code == 200
    assert r.json() == {"ingestedTelemetry": 1, "ingestedAlerts": 1}

    latest = client.get("/telemetry/latest", headers=hdrs).json()
    assert latest["bpm"] == 135

    alerts = client.get("/alerts", headers=hdrs).json()["items"]
    assert len(alerts) == 1 and alerts[0]["acknowledged"] is False

    ack = client.patch(f"/alerts/{alerts[0]['alertTs']}/ack", headers=hdrs)
    assert ack.status_code == 200
    assert client.get("/alerts", headers=hdrs).json()["items"][0]["acknowledged"] is True


def test_iot_ingest_broadcasts_over_websocket() -> None:
    with client.websocket_connect("/ws") as ws:
        r = client.post(
            "/internal/iot/ingest",
            json={"type": "telemetry", "data": {"bpm": 81.5, "spo2": 98.2, "tempBodyC": 36.7}},
        )
        assert r.status_code == 200
        msg = ws.receive_json()
        assert msg["type"] == "telemetry"
        assert msg["data"]["bpm"] == 81.5


def test_auth_register_and_login() -> None:
    r1 = client.post("/auth/register", json={"email": "new@vitalguard.ro", "password": "Password123", "fullName": "Ana"})
    assert r1.status_code == 200
    assert r1.json()["token"].startswith("dev-")

    r2 = client.post("/auth/login", json={"email": "new@vitalguard.ro", "password": "Password123"})
    assert r2.status_code == 200
    assert r2.json()["email"] == "new@vitalguard.ro"

    r3 = client.post("/auth/login", json={"email": "new@vitalguard.ro", "password": "wrong"})
    assert r3.status_code == 401


def test_ai_analyze_and_history_endpoints() -> None:
    import numpy as np
    from ml.train_ecg_cnn import synthesize_ecg_strip

    hdrs = {"X-User-Id": "demo-user"}
    strip = synthesize_ecg_strip("AFIB_IRREGULAR", np.random.default_rng(7)).tolist()
    r = client.post(
        "/ai/analyze",
        headers=hdrs,
        json={
            "telemetryWindow": [
                {"timestamp": 1765567200, "bpm": 128, "spo2": 89.2, "hrvRmssd": 12.0, "tempBodyC": 36.2, "activityLevel": 0.04, "posture": "UPRIGHT"},
                {"timestamp": 1765567230, "bpm": 136, "spo2": 88.0, "hrvRmssd": 10.5, "tempBodyC": 36.1, "activityLevel": 0.04, "posture": "UPRIGHT"},
            ],
            "ecgSamplesMv": strip,
            "ecgSampleRateHz": 250,
            "leadsOff": False,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["risk"]["riskLevel"] == "HIGH"
    assert body["risk"]["predictedCondition"] == "SHOCK_ANAPHYLAXIS_RISK"
    assert body["ecg"]["rhythmClass"] == "AFIB_IRREGULAR"
    assert len(body["insight"]["recommendations"]) >= 1

    hist = client.get("/ai/history", headers=hdrs).json()["items"]
    assert len(hist) >= 1
    assert hist[0]["risk"]["predictedCondition"] == "SHOCK_ANAPHYLAXIS_RISK"
