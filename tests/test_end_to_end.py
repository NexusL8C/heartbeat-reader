"""End-to-end integration tests: Pi Firmware Simulator <-> WebSocket <-> Cloud Mirror <-> Web UI."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile

from fastapi.testclient import TestClient
import pytest
import websockets
import yaml

from firmware.main import VitalGuardRuntime

# Use isolated temporary SQLite DB for cloud mirror check
_fd, _e2e_db = tempfile.mkstemp(suffix=".db")
os.close(_fd)
os.environ["VITALGUARD_LOCAL_DB"] = _e2e_db
from cloud.local_dev_server import app as cloud_app  # noqa: E402


def test_aws_sam_template_has_valid_yaml_structure() -> None:
    """Validates cloud/template.yaml parses cleanly including CloudFormation tags."""
    class CfnLoader(yaml.SafeLoader):
        pass

    def _cfn_tag(loader: yaml.SafeLoader, tag_suffix: str, node: yaml.Node):
        if isinstance(node, yaml.ScalarNode):
            return {f"!{tag_suffix}": loader.construct_scalar(node)}
        if isinstance(node, yaml.SequenceNode):
            return {f"!{tag_suffix}": loader.construct_sequence(node)}
        return {f"!{tag_suffix}": loader.construct_mapping(node)}

    CfnLoader.add_multi_constructor("!", _cfn_tag)

    template_path = os.path.join(os.path.dirname(__file__), "..", "cloud", "template.yaml")
    with open(template_path, "r", encoding="utf-8") as fh:
        doc = yaml.load(fh, Loader=CfnLoader)

    assert doc["Transform"] == "AWS::Serverless-2016-10-31"
    resources = doc["Resources"]
    for required in (
        "VitalGuardUserPool",
        "UsersTable",
        "MeasurementsTable",
        "SessionsTable",
        "AlertsTable",
        "AiPredictionsTable",
        "AiInferenceFunction",
        "EcgArchiveBucket",
        "VitalGuardHttpApi",
        "VitalGuardWsApi",
        "VitalGuardThing",
        "TelemetryTopicRule",
        "EcgTopicRule",
        "AlertsTopicRule",
    ):
        assert required in resources, f"Missing AWS resource: {required}"


def test_companion_web_dashboard_served_by_cloud_mirror() -> None:
    client = TestClient(cloud_app)
    r_index = client.get("/")
    assert r_index.status_code == 200
    assert "VitalGuard Cloud Monitor" in r_index.text

    r_js = client.get("/web/app.js")
    assert r_js.status_code == 200
    assert "drawEcg" in r_js.text


def test_firmware_simulator_live_websocket_stream_and_commands() -> None:
    async def _run_check() -> None:
        fd, buf_db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        cfg = {
            "device_id": "e2e-test-pi",
            "transport": {
                "ble": {"enabled": False},
                "aws_iot": {"enabled": False},
                "cloud_bridge": {"enabled": False},
                "local_ws": {"enabled": True, "host": "127.0.0.1", "port": 18765},
            },
            "offline_buffer": {"db_path": buf_db, "max_records": 100},
        }
        runtime = VitalGuardRuntime(cfg, simulate=True, initial_scenario="NORMAL")
        task = asyncio.create_task(runtime.run())
        try:
            await asyncio.sleep(0.35)
            async with websockets.connect("ws://127.0.0.1:18765") as ws:
                saw_ecg = False
                saw_telemetry = False
                saw_anaphylaxis_alert = False

                # Switch scenario remotely via WebSocket control command
                await ws.send(json.dumps({"command": "set_scenario", "scenario": "ANAPHYLAXIS"}))
                # Update personalized thresholds remotely
                await ws.send(json.dumps({"command": "update_config", "config": {"anaphylaxisBpm": 115}}))

                deadline = asyncio.get_running_loop().time() + 4.5
                while asyncio.get_running_loop().time() < deadline:
                    raw = await asyncio.wait_for(ws.recv(), timeout=2.0)
                    msg = json.loads(raw)
                    if msg.get("type") == "ecg":
                        assert len(msg["data"]["samplesMv"]) > 0
                        saw_ecg = True
                    elif msg.get("type") == "telemetry":
                        assert msg["data"]["scenario"] == "ANAPHYLAXIS"
                        assert msg["data"]["spo2"] < 92.0
                        saw_telemetry = True
                    elif msg.get("type") == "alert" and msg["data"].get("type") == "ANAPHYLAXIS":
                        saw_anaphylaxis_alert = True
                    if saw_ecg and saw_telemetry and saw_anaphylaxis_alert:
                        break

                assert saw_ecg, "Did not receive ECG waveform chunk over WS"
                assert saw_telemetry, "Did not receive telemetry snapshot over WS"
                assert saw_anaphylaxis_alert, "Did not receive ANAPHYLAXIS alert over WS"
        finally:
            runtime._stop_event.set()
            await asyncio.wait_for(task, timeout=3.0)
            if os.path.exists(buf_db):
                os.remove(buf_db)

    asyncio.run(_run_check())
