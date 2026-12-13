"""AWS Lambda REST API handler for VitalGuard (API Gateway HTTP API v2)."""

from __future__ import annotations

from decimal import Decimal
import json
import os
import time
import uuid
from typing import Any, Dict

import boto3
from boto3.dynamodb.conditions import Key

dynamodb = boto3.resource("dynamodb")
s3_client = boto3.client("s3")
iot_data = boto3.client("iot-data")

USERS_TABLE = dynamodb.Table(os.environ["USERS_TABLE"])
MEASUREMENTS_TABLE = dynamodb.Table(os.environ["MEASUREMENTS_TABLE"])
SESSIONS_TABLE = dynamodb.Table(os.environ["SESSIONS_TABLE"])
ALERTS_TABLE = dynamodb.Table(os.environ["ALERTS_TABLE"])
ECG_BUCKET = os.environ["ECG_BUCKET"]
DEFAULT_DEVICE_ID = os.environ.get("DEFAULT_DEVICE_ID", "vitalguard-pi-01")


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
            "Access-Control-Allow-Methods": "GET,POST,PUT,PATCH,DELETE,OPTIONS",
        },
        "body": json.dumps(_from_decimal(body)),
    }


def _extract_user_id(event: Dict[str, Any]) -> str:
    # Prefer Cognito JWT sub claim when authenticated; fall back to X-User-Id / demo-user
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


def _parse_body(event: Dict[str, Any]) -> Dict[str, Any]:
    raw = event.get("body")
    if not raw:
        return {}
    return json.loads(raw)


def lambda_handler(event: Dict[str, Any], _context: Any) -> Dict[str, Any]:
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    path = event.get("rawPath", "/")
    path_params = event.get("pathParameters") or {}
    user_id = _extract_user_id(event)

    if method == "OPTIONS":
        return _response(200, {"ok": True})

    if path == "/health":
        return _response(200, {"status": "ok", "service": "vitalguard-aws", "timestamp": time.time()})

    # --- Profile ---
    if path == "/profile" and method == "GET":
        item = USERS_TABLE.get_item(Key={"userId": user_id}).get("Item") or {"userId": user_id}
        return _response(200, item.get("profile", {}))

    if path == "/profile" and method == "PUT":
        profile = _parse_body(event)
        USERS_TABLE.update_item(
            Key={"userId": user_id},
            UpdateExpression="SET profile = :p, updatedAt = :ts",
            ExpressionAttributeValues={":p": _to_decimal(profile), ":ts": _to_decimal(time.time())},
        )
        return _response(200, profile)

    # --- Thresholds (also syncs to AWS IoT Device Shadow!) ---
    if path == "/thresholds" and method == "GET":
        item = USERS_TABLE.get_item(Key={"userId": user_id}).get("Item") or {}
        return _response(200, item.get("thresholds", {}))

    if path == "/thresholds" and method == "PUT":
        thresholds = _parse_body(event)
        USERS_TABLE.update_item(
            Key={"userId": user_id},
            UpdateExpression="SET thresholds = :t, updatedAt = :ts",
            ExpressionAttributeValues={":t": _to_decimal(thresholds), ":ts": _to_decimal(time.time())},
        )
        device_id = thresholds.get("deviceId", DEFAULT_DEVICE_ID)
        try:
            shadow_payload = json.dumps({"state": {"desired": thresholds}}).encode("utf-8")
            iot_data.update_thing_shadow(thingName=device_id, payload=shadow_payload)
        except Exception as exc:
            # Do not fail API save if device shadow hasn't been initialized yet
            print(f"Shadow sync skipped: {exc}")
        return _response(200, thresholds)

    # --- Body Measurements ---
    if path == "/measurements" and method == "GET":
        res = MEASUREMENTS_TABLE.query(
            KeyConditionExpression=Key("userId").eq(user_id),
            ScanIndexForward=False,
            Limit=100,
        )
        return _response(200, {"items": res.get("Items", [])})

    if path == "/measurements" and method == "POST":
        body = _parse_body(event)
        measured_at = str(body.get("measuredAt") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        item = {"userId": user_id, "measuredAt": measured_at, **body}
        MEASUREMENTS_TABLE.put_item(Item=_to_decimal(item))
        return _response(201, item)

    if path.startswith("/measurements/") and method == "DELETE":
        measured_at = path_params.get("measuredAt") or path.rsplit("/", 1)[-1]
        MEASUREMENTS_TABLE.delete_item(Key={"userId": user_id, "measuredAt": measured_at})
        return _response(200, {"deleted": measured_at})

    # --- Recording Sessions + S3 ECG Archive ---
    if path == "/sessions" and method == "GET":
        res = SESSIONS_TABLE.query(
            KeyConditionExpression=Key("userId").eq(user_id),
            ScanIndexForward=False,
            Limit=50,
        )
        return _response(200, {"items": res.get("Items", [])})

    if path == "/sessions" and method == "POST":
        body = _parse_body(event)
        session_id = str(body.get("sessionId") or uuid.uuid4())
        ecg_samples = body.pop("ecgSamplesMv", None)
        s3_key = None

        if ecg_samples:
            s3_key = f"ecg/{user_id}/{session_id}.json"
            s3_client.put_object(
                Bucket=ECG_BUCKET,
                Key=s3_key,
                Body=json.dumps({"sessionId": session_id, "samplesMv": ecg_samples}).encode("utf-8"),
                ContentType="application/json",
            )

        item = {
            "userId": user_id,
            "sessionId": session_id,
            "createdAt": body.get("createdAt") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "ecgS3Key": s3_key,
            **body,
        }
        SESSIONS_TABLE.put_item(Item=_to_decimal(item))
        return _response(201, item)

    if path.startswith("/sessions/") and method == "GET":
        session_id = path_params.get("sessionId") or path.rsplit("/", 1)[-1]
        item = SESSIONS_TABLE.get_item(Key={"userId": user_id, "sessionId": session_id}).get("Item")
        if not item:
            return _response(404, {"error": "Session not found"})
        if item.get("ecgS3Key"):
            item["ecgDownloadUrl"] = s3_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": ECG_BUCKET, "Key": item["ecgS3Key"]},
                ExpiresIn=900,
            )
        return _response(200, item)

    # --- Alerts ---
    if path == "/alerts" and method == "GET":
        res = ALERTS_TABLE.query(
            KeyConditionExpression=Key("userId").eq(user_id),
            ScanIndexForward=False,
            Limit=100,
        )
        return _response(200, {"items": res.get("Items", [])})

    if path.startswith("/alerts/") and path.endswith("/ack") and method == "PATCH":
        alert_ts = path_params.get("alertTs") or path.split("/")[-2]
        ALERTS_TABLE.update_item(
            Key={"userId": user_id, "alertTs": alert_ts},
            UpdateExpression="SET acknowledged = :ack",
            ExpressionAttributeValues={":ack": True},
        )
        return _response(200, {"alertTs": alert_ts, "acknowledged": True})

    # --- Latest Telemetry & BLE Mobile Gateway Batch Upload ---
    if path == "/telemetry/latest" and method == "GET":
        item = USERS_TABLE.get_item(Key={"userId": user_id}).get("Item") or {}
        return _response(200, item.get("latestTelemetry") or {})

    if path == "/telemetry/batch" and method == "POST":
        body = _parse_body(event)
        records = body.get("telemetry", [])
        alerts = body.get("alerts", [])
        if records:
            USERS_TABLE.update_item(
                Key={"userId": user_id},
                UpdateExpression="SET latestTelemetry = :t, updatedAt = :ts",
                ExpressionAttributeValues={":t": _to_decimal(records[-1]), ":ts": _to_decimal(time.time())},
            )
        for alert in alerts:
            alert_ts = str(alert.get("timestamp") or time.time())
            ALERTS_TABLE.put_item(
                Item=_to_decimal({"userId": user_id, "alertTs": alert_ts, "acknowledged": False, **alert})
            )
        return _response(200, {"ingestedTelemetry": len(records), "ingestedAlerts": len(alerts)})

    return _response(404, {"error": f"Route not found: {method} {path}"})
