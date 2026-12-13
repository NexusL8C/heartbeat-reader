"""AWS Lambda triggered by AWS IoT Core Topic Rules (telemetry, ecg, alerts).

Persists latest vitals & alerts to DynamoDB, fans out critical events to Amazon SNS,
and broadcasts live frames to all connected WebSocket mobile & web clients.
"""

from __future__ import annotations

from decimal import Decimal
import json
import os
import time
from typing import Any, Dict

import boto3

dynamodb = boto3.resource("dynamodb")
sns_client = boto3.client("sns")

USERS_TABLE = dynamodb.Table(os.environ["USERS_TABLE"])
ALERTS_TABLE = dynamodb.Table(os.environ["ALERTS_TABLE"])
CONNECTIONS_TABLE = dynamodb.Table(os.environ["CONNECTIONS_TABLE"])
ALERTS_TOPIC_ARN = os.environ.get("ALERTS_TOPIC_ARN", "")
WS_MANAGEMENT_ENDPOINT = os.environ.get("WS_MANAGEMENT_ENDPOINT", "")


def _to_decimal(obj: Any) -> Any:
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _to_decimal(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_decimal(v) for v in obj]
    return obj


def _broadcast_websocket(event_type: str, payload: Dict[str, Any]) -> None:
    if not WS_MANAGEMENT_ENDPOINT:
        return
    apigw = boto3.client("apigatewaymanagementapi", endpoint_url=WS_MANAGEMENT_ENDPOINT)
    message = json.dumps({"type": event_type, "data": payload}).encode("utf-8")

    resp = CONNECTIONS_TABLE.scan(ProjectionExpression="connectionId")
    for item in resp.get("Items", []):
        conn_id = item["connectionId"]
        try:
            apigw.post_to_connection(ConnectionId=conn_id, Data=message)
        except apigw.exceptions.GoneException:
            CONNECTIONS_TABLE.delete_item(Key={"connectionId": conn_id})
        except Exception as exc:
            print(f"WS post failed for {conn_id}: {exc}")


def lambda_handler(event: Dict[str, Any], _context: Any) -> Dict[str, Any]:
    event_type = event.pop("_eventType", "telemetry")
    user_id = str(event.get("userId", "demo-user"))

    if event_type == "telemetry":
        USERS_TABLE.update_item(
            Key={"userId": user_id},
            UpdateExpression="SET latestTelemetry = :t, updatedAt = :ts",
            ExpressionAttributeValues={":t": _to_decimal(event), ":ts": _to_decimal(time.time())},
        )

    elif event_type == "alert":
        alert_ts = str(event.get("timestamp") or time.time())
        ALERTS_TABLE.put_item(
            Item=_to_decimal({"userId": user_id, "alertTs": alert_ts, "acknowledged": False, **event})
        )
        if ALERTS_TOPIC_ARN and event.get("severity") in ("CRITICAL", "HIGH"):
            try:
                sns_client.publish(
                    TopicArn=ALERTS_TOPIC_ARN,
                    Subject=f"VitalGuard {event.get('severity')}: {event.get('type')}",
                    Message=json.dumps(event, indent=2),
                )
            except Exception as exc:
                print(f"SNS publish skipped: {exc}")

    # Broadcast telemetry, ECG chunks, and alerts in real time over WebSockets
    _broadcast_websocket(event_type, event)
    return {"status": "ok", "eventType": event_type}
