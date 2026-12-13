"""AWS Lambda handling WebSocket $connect, $disconnect, and $default routes."""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict

import boto3

dynamodb = boto3.resource("dynamodb")
CONNECTIONS_TABLE = dynamodb.Table(os.environ["CONNECTIONS_TABLE"])


def lambda_handler(event: Dict[str, Any], _context: Any) -> Dict[str, Any]:
    rc = event.get("requestContext", {})
    route = rc.get("routeKey", "$default")
    conn_id = rc.get("connectionId")

    if not conn_id:
        return {"statusCode": 400, "body": "Missing connectionId"}

    if route == "$connect":
        CONNECTIONS_TABLE.put_item(
            Item={
                "connectionId": conn_id,
                "connectedAt": int(time.time()),
                "ttl": int(time.time()) + 6 * 3600,
            }
        )
        return {"statusCode": 200, "body": "Connected"}

    if route == "$disconnect":
        CONNECTIONS_TABLE.delete_item(Key={"connectionId": conn_id})
        return {"statusCode": 200, "body": "Disconnected"}

    return {"statusCode": 200, "body": json.dumps({"ok": True})}
