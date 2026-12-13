"""AWS IoT Core MQTT over TLS (X.509) client with Device Shadow sync & offline replay."""

from __future__ import annotations

import json
import logging
import os
import ssl
from typing import Any, Callable, Dict, Optional

from firmware.transport.offline_buffer import OfflineBuffer

logger = logging.getLogger(__name__)


class AwsIotClient:
    """Connects Raspberry Pi to AWS IoT Core (eu-central-1) using paho-mqtt over TLS 1.2."""

    def __init__(
        self,
        device_id: str,
        endpoint: str,
        root_ca: str,
        cert_file: str,
        private_key: str,
        port: int = 8883,
        offline_buffer: Optional[OfflineBuffer] = None,
        on_shadow_config: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.device_id = device_id
        self.endpoint = endpoint
        self.port = port
        self.root_ca = root_ca
        self.cert_file = cert_file
        self.private_key = private_key
        self._buffer = offline_buffer
        self._on_shadow_config = on_shadow_config

        self._client = None
        self.connected = False

        self.topic_telemetry = f"vitals/{device_id}/telemetry"
        self.topic_ecg = f"vitals/{device_id}/ecg"
        self.topic_alerts = f"vitals/{device_id}/alerts"
        self.topic_shadow_delta = f"$aws/things/{device_id}/shadow/update/delta"
        self.topic_shadow_update = f"$aws/things/{device_id}/shadow/update"

    def start(self) -> bool:
        if not self.endpoint:
            logger.info("AWS IoT endpoint not configured — skipping MQTT connection.")
            return False

        for path in (self.root_ca, self.cert_file, self.private_key):
            if not os.path.exists(path):
                logger.warning("AWS IoT certificate missing (%s) — skipping MQTT connection.", path)
                return False

        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            logger.warning("`paho-mqtt` not installed — skipping AWS IoT connection.")
            return False

        # Compatible with paho-mqtt v2 and v1
        if hasattr(mqtt, "CallbackAPIVersion"):
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.device_id)
        else:
            client = mqtt.Client(client_id=self.device_id)

        client.tls_set(
            ca_certs=self.root_ca,
            certfile=self.cert_file,
            keyfile=self.private_key,
            tls_version=ssl.PROTOCOL_TLS_CLIENT,
        )

        def on_connect(_client: Any, _userdata: Any, _flags: Any, rc: Any, *_args: Any) -> None:
            ok = (rc == 0) if isinstance(rc, int) else (not getattr(rc, "is_failure", False))
            self.connected = ok
            if ok:
                logger.info("Connected to AWS IoT Core: %s", self.endpoint)
                client.subscribe(self.topic_shadow_delta, qos=1)
                self.flush_offline_buffer()
            else:
                logger.error("AWS IoT Core connection refused (rc=%s)", rc)

        def on_disconnect(_client: Any, _userdata: Any, *_args: Any) -> None:
            self.connected = False
            logger.warning("Disconnected from AWS IoT Core; buffering telemetry locally.")

        def on_message(_client: Any, _userdata: Any, msg: Any) -> None:
            if msg.topic == self.topic_shadow_delta and self._on_shadow_config:
                try:
                    data = json.loads(msg.payload.decode("utf-8"))
                    delta_state = data.get("state", {})
                    if delta_state:
                        logger.info("Received AWS IoT Shadow threshold update: %s", delta_state)
                        self._on_shadow_config(delta_state)
                except Exception as exc:
                    logger.error("Failed parsing AWS shadow delta: %s", exc)

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        client.reconnect_delay_set(min_delay=2, max_delay=30)

        try:
            client.connect_async(self.endpoint, self.port, keepalive=60)
            client.loop_start()
            self._client = client
            return True
        except Exception as exc:
            logger.error("Failed starting AWS IoT MQTT loop: %s", exc)
            return False

    def stop(self) -> None:
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass
            self._client = None
        self.connected = False

    def publish(self, topic: str, payload: Dict[str, Any], qos: int = 0, buffer_on_fail: bool = True) -> bool:
        if self._client is not None and self.connected:
            try:
                info = self._client.publish(topic, json.dumps(payload), qos=qos)
                if info.rc == 0:
                    return True
            except Exception as exc:
                logger.debug("AWS MQTT publish error: %s", exc)

        if buffer_on_fail and self._buffer is not None:
            self._buffer.enqueue(topic, payload)
        return False

    def publish_telemetry(self, payload: Dict[str, Any]) -> bool:
        return self.publish(self.topic_telemetry, payload, qos=0, buffer_on_fail=True)

    def publish_ecg(self, payload: Dict[str, Any]) -> bool:
        # High-rate live ECG is not queued in SQLite to avoid saturating SD card storage
        return self.publish(self.topic_ecg, payload, qos=0, buffer_on_fail=False)

    def publish_alert(self, payload: Dict[str, Any]) -> bool:
        return self.publish(self.topic_alerts, payload, qos=1, buffer_on_fail=True)

    def report_shadow_config(self, config_dict: Dict[str, Any]) -> None:
        shadow_doc = {"state": {"reported": config_dict}}
        self.publish(self.topic_shadow_update, shadow_doc, qos=1, buffer_on_fail=False)

    def flush_offline_buffer(self) -> int:
        if self._buffer is None or not self.connected or self._client is None:
            return 0
        sent_ids = []
        for row_id, topic, payload in self._buffer.peek_batch(limit=100):
            info = self._client.publish(topic, json.dumps(payload), qos=1)
            if info.rc == 0:
                sent_ids.append(row_id)
            else:
                break
        if sent_ids:
            self._buffer.delete_ids(sent_ids)
            logger.info("Replayed %d buffered records to AWS IoT Core.", len(sent_ids))
        return len(sent_ids)
