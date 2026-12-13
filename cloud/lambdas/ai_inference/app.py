"""AWS Lambda handler for VitalGuard 3-Layer Hybrid AI Inference (POST /ai/analyze, GET /ai/history).

Loads trained model artifacts (.joblib / .onnx) from S3 into /tmp on cold start,
reads the user's profile, body measurements, and past alerts from DynamoDB,
runs Layer 1 (Risk), Layer 2 (ECG Rhythm), and Layer 3 (Amazon Bedrock / clinical explainer),
and persists assessments into AiPredictionsTable.
"""

from __future__ import annotations

from decimal import Decimal
import json
import os
import time
from typing import Any, Dict

import boto3
from boto3.dynamodb.conditions import Key

dynamodb = boto3.resource("dynamodb")
s3_client = boto3.client("s3")

USERS_TABLE = dynamodb.Table(os.environ["USERS_TABLE"])
MEASUREMENTS_TABLE = dynamodb.Table(os.environ["MEASUREMENTS_TABLE"])
ALERTS_TABLE = dynamodb.Table(os.environ["ALERTS_TABLE"])
AI_PREDICTIONS_TABLE = dynamodb.Table(os.environ["AI_PREDICTIONS_TABLE"])
ECG_BUCKET = os.environ["ECG_BUCKET"]
MODEL_PREFIX = os.environ.get("AI_MODEL_S3_PREFIX", "models/")
TMP_MODELS_DIR = "/tmp/vitalguard_models"

_ENGINE = None


def _to_decimal(obj: Any) -> Any:
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _to_decimal(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_decimal(v) for v in obj]
    return obj


def _from_decimal(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    if isinstance(obj, dict):
        return {k: _from_decimal(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_from_decimal(v) for v in obj]
    return obj


def _response(status: int, body: Any) -> Dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Authorization,Content-Type,X-User-Id",
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
        },
        "body": json.dumps(_from_decimal(body)),
    }


def _extract_user_id(event: Dict[str, Any]) -> str:
    claims = (
        event.get("requestContext", {})
        .get("authorizer", {})
        .get("jwt", {})
        .get("claims", {})
    )
    if claims.get("sub"):
        return str(claims["sub"])
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    return headers.get("x-user-id", "demo-user")


def _get_engine():
    global _ENGINE
    if _ENGINE is not None:
        return _ENGINE

    os.makedirs(TMP_MODELS_DIR, exist_ok=True)
    for fname in ("risk_model.joblib", "ecg_cnn.onnx", "ecg_cnn.onnx.data", "ecg_rhythm_model.joblib"):
        local_path = os.path.join(TMP_MODELS_DIR, fname)
        if not os.path.exists(local_path):
            try:
                s3_client.download_file(ECG_BUCKET, f"{MODEL_PREFIX}{fname}", local_path)
            except Exception:
                # Model may be optional (e.g. using sklearn baseline before ONNX upload)
                pass

    from ml.inference import VitalGuardAiEngine

    _ENGINE = VitalGuardAiEngine(
        artifacts_dir=TMP_MODELS_DIR,
        bedrock_enabled=os.environ.get("BEDROCK_ENABLED", "true").lower() == "true",
        bedrock_model_id=os.environ.get("BEDROCK_MODEL_ID", "eu.amazon.nova-lite-v1:0"),
        aws_region=os.environ.get("AWS_REGION", "eu-central-1"),
    )
    return _ENGINE


def lambda_handler(event: Dict[str, Any], _context: Any) -> Dict[str, Any]:
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    path = event.get("rawPath", "/")
    user_id = _extract_user_id(event)

    if method == "OPTIONS":
        return _response(200, {"ok": True})

    if path == "/ai/history" and method == "GET":
        res = AI_PREDICTIONS_TABLE.query(
            KeyConditionExpression=Key("userId").eq(user_id),
            ScanIndexForward=False,
            Limit=25,
        )
        return _response(200, {"items": res.get("Items", [])})

    if path == "/ai/analyze" and method == "POST":
        body = json.loads(event.get("body") or "{}")

        user_item = _from_decimal(USERS_TABLE.get_item(Key={"userId": user_id}).get("Item") or {})
        profile = body.get("profile") or user_item.get("profile") or {}

        meas_resp = MEASUREMENTS_TABLE.query(
            KeyConditionExpression=Key("userId").eq(user_id),
            ScanIndexForward=False,
            Limit=1,
        )
        meas_items = _from_decimal(meas_resp.get("Items") or [])
        latest_measurement = body.get("latestMeasurement") or (meas_items[0] if meas_items else {})

        alerts_resp = ALERTS_TABLE.query(
            KeyConditionExpression=Key("userId").eq(user_id),
            ScanIndexForward=False,
            Limit=30,
        )
        recent_alerts = body.get("recentAlerts") or _from_decimal(alerts_resp.get("Items") or [])

        telemetry_window = body.get("telemetryWindow") or []
        if not telemetry_window and user_item.get("latestTelemetry"):
            telemetry_window = [user_item["latestTelemetry"]]

        ecg_samples = body.get("ecgSamplesMv") or []
        ecg_sr = int(body.get("ecgSampleRateHz") or 250)
        leads_off = bool(body.get("leadsOff", False))

        engine = _get_engine()
        result = engine.analyze(
            telemetry_window=telemetry_window,
            ecg_samples_mv=ecg_samples,
            ecg_sample_rate_hz=ecg_sr,
            leads_off=leads_off,
            profile=profile,
            latest_measurement=latest_measurement,
            recent_alerts=recent_alerts,
        )

        # Persist assessment in DynamoDB
        AI_PREDICTIONS_TABLE.put_item(
            Item=_to_decimal({"userId": user_id, "analyzedAt": result["analyzedAt"], **result})
        )
        return _response(200, result)

    return _response(404, {"error": f"Route not found: {method} {path}"})
