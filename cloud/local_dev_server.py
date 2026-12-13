"""Local FastAPI + SQLite drop-in mirror of the VitalGuard AWS backend.

Exposes the exact same REST routes & WebSocket live stream as `cloud/template.yaml`,
so the React Native phone app, Web Viewer, and Raspberry Pi simulator can be developed
and demonstrated end-to-end on localhost/LAN before deploying to real AWS.

Run:
    python -m uvicorn cloud.local_dev_server:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

from collections import defaultdict, deque
import hashlib
import json
import os
import secrets
import sqlite3
import threading
import time
import uuid
from typing import Any, Deque, Dict, List, Optional, Set

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from ml.inference import VitalGuardAiEngine

DB_PATH = os.environ.get("VITALGUARD_LOCAL_DB", os.path.join(os.path.dirname(__file__), "local_cloud.db"))


class LocalStore:
    """Thread-safe SQLite store mirroring the DynamoDB tables + S3 ECG blobs."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT UNIQUE,
                    password_hash TEXT,
                    profile_json TEXT DEFAULT '{}',
                    thresholds_json TEXT DEFAULT '{}',
                    latest_telemetry_json TEXT DEFAULT '{}',
                    updated_at REAL
                );
                CREATE TABLE IF NOT EXISTS measurements (
                    user_id TEXT NOT NULL,
                    measured_at TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    PRIMARY KEY (user_id, measured_at)
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    meta_json TEXT NOT NULL,
                    ecg_json TEXT,
                    PRIMARY KEY (user_id, session_id)
                );
                CREATE TABLE IF NOT EXISTS alerts (
                    user_id TEXT NOT NULL,
                    alert_ts TEXT NOT NULL,
                    acknowledged INTEGER DEFAULT 0,
                    data_json TEXT NOT NULL,
                    PRIMARY KEY (user_id, alert_ts)
                );
                CREATE TABLE IF NOT EXISTS ai_predictions (
                    user_id TEXT NOT NULL,
                    analyzed_at TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    PRIMARY KEY (user_id, analyzed_at)
                );
                """
            )
            self._conn.commit()
            self._seed_demo_user()

    def _seed_demo_user(self) -> None:
        cur = self._conn.execute("SELECT user_id FROM users WHERE user_id = 'demo-user'")
        if cur.fetchone() is not None:
            return
        default_profile = {
            "fullName": "Alex Popescu",
            "dateOfBirth": "2002-05-14",
            "sex": "male",
            "bloodType": "O+",
            "allergies": ["Peanuts", "Bee venom"],
            "conditions": ["History of mild allergic reactions"],
            "medications": ["EpiPen 0.3mg (carry)"],
            "emergencyContacts": [
                {"name": "Emergency Services", "phone": "112", "relation": "Emergency"},
                {"name": "Maria Popescu", "phone": "+40721000000", "relation": "Mother"},
            ],
        }
        default_thresholds = {
            "autoPersonalize": True,
            "minBpm": 50,
            "maxBpm": 120,
            "minSpo2": 92,
            "lowTempC": 35.0,
            "highTempC": 38.0,
            "anaphylaxisBpm": 120,
            "anaphylaxisSpo2": 92,
            "fallGThreshold": 2.5,
            "tempCalibrationOffsetC": 0.6,
        }
        self._conn.execute(
            """
            INSERT INTO users (user_id, email, password_hash, profile_json, thresholds_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "demo-user",
                "demo@vitalguard.local",
                hashlib.sha256(b"VitalGuard2026").hexdigest(),
                json.dumps(default_profile),
                json.dumps(default_thresholds),
                time.time(),
            ),
        )
        # Seed two initial body measurements so charts render immediately
        initial_measurements = [
            {
                "measuredAt": "2026-11-15T09:00:00Z",
                "heightCm": 178,
                "weightKg": 75.8,
                "waistCm": 82,
                "chestCm": 98,
                "neckCm": 38,
                "hipCm": 96,
                "restingHr": 68,
                "notes": "Baseline measurement",
            },
            {
                "measuredAt": "2026-12-01T09:00:00Z",
                "heightCm": 178,
                "weightKg": 74.9,
                "waistCm": 81,
                "chestCm": 98.5,
                "neckCm": 38,
                "hipCm": 95.5,
                "restingHr": 66,
                "notes": "Monthly check-in",
            },
        ]
        for m in initial_measurements:
            self._conn.execute(
                "INSERT OR IGNORE INTO measurements (user_id, measured_at, data_json) VALUES (?, ?, ?)",
                ("demo-user", m["measuredAt"], json.dumps(m)),
            )
        self._conn.commit()

    def ensure_user(self, user_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO users (user_id, updated_at) VALUES (?, ?)",
                (user_id, time.time()),
            )
            self._conn.commit()

    def get_user_field(self, user_id: str, field: str) -> Dict[str, Any]:
        self.ensure_user(user_id)
        with self._lock:
            row = self._conn.execute(f"SELECT {field} FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row or not row[0]:
            return {}
        return json.loads(row[0])

    def set_user_field(self, user_id: str, field: str, value: Dict[str, Any]) -> None:
        self.ensure_user(user_id)
        with self._lock:
            self._conn.execute(
                f"UPDATE users SET {field} = ?, updated_at = ? WHERE user_id = ?",
                (json.dumps(value), time.time(), user_id),
            )
            self._conn.commit()

    def list_measurements(self, user_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT data_json FROM measurements WHERE user_id = ? ORDER BY measured_at DESC LIMIT 100",
                (user_id,),
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def put_measurement(self, user_id: str, measured_at: str, data: Dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO measurements (user_id, measured_at, data_json) VALUES (?, ?, ?)",
                (user_id, measured_at, json.dumps(data)),
            )
            self._conn.commit()

    def delete_measurement(self, user_id: str, measured_at: str) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM measurements WHERE user_id = ? AND measured_at = ?",
                (user_id, measured_at),
            )
            self._conn.commit()

    def list_sessions(self, user_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT meta_json FROM sessions WHERE user_id = ? ORDER BY created_at DESC LIMIT 50",
                (user_id,),
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def put_session(
        self, user_id: str, session_id: str, created_at: str, meta: Dict[str, Any], ecg_samples: Optional[List[float]]
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO sessions (user_id, session_id, created_at, meta_json, ecg_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, session_id, created_at, json.dumps(meta), json.dumps(ecg_samples) if ecg_samples else None),
            )
            self._conn.commit()

    def get_session(self, user_id: str, session_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT meta_json, ecg_json FROM sessions WHERE user_id = ? AND session_id = ?",
                (user_id, session_id),
            ).fetchone()
        if not row:
            return None
        meta = json.loads(row[0])
        if row[1]:
            meta["ecgSamplesMv"] = json.loads(row[1])
        return meta

    def list_alerts(self, user_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT alert_ts, acknowledged, data_json FROM alerts WHERE user_id = ? ORDER BY alert_ts DESC LIMIT 100",
                (user_id,),
            ).fetchall()
        out = []
        for r in rows:
            item = json.loads(r[2])
            item["alertTs"] = r[0]
            item["acknowledged"] = bool(r[1])
            out.append(item)
        return out

    def put_alert(self, user_id: str, alert_ts: str, data: Dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO alerts (user_id, alert_ts, acknowledged, data_json) VALUES (?, ?, 0, ?)",
                (user_id, alert_ts, json.dumps(data)),
            )
            self._conn.commit()

    def ack_alert(self, user_id: str, alert_ts: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE alerts SET acknowledged = 1 WHERE user_id = ? AND alert_ts = ?",
                (user_id, alert_ts),
            )
            self._conn.commit()

    def put_ai_prediction(self, user_id: str, analyzed_at: str, data: Dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO ai_predictions (user_id, analyzed_at, data_json) VALUES (?, ?, ?)",
                (user_id, analyzed_at, json.dumps(data)),
            )
            self._conn.commit()

    def list_ai_predictions(self, user_id: str, limit: int = 25) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT data_json FROM ai_predictions WHERE user_id = ? ORDER BY analyzed_at DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def register_user(self, email: str, password: str, full_name: str = "") -> Dict[str, Any]:
        user_id = f"user-{uuid.uuid4().hex[:10]}"
        pw_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
        profile = {"fullName": full_name or email.split("@")[0], "allergies": [], "emergencyContacts": []}
        with self._lock:
            try:
                self._conn.execute(
                    "INSERT INTO users (user_id, email, password_hash, profile_json, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (user_id, email.lower().strip(), pw_hash, json.dumps(profile), time.time()),
                )
                self._conn.commit()
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="Email already registered")
        return {"userId": user_id, "email": email.lower().strip(), "token": f"dev-{user_id}-{secrets.token_hex(8)}"}

    def login_user(self, email: str, password: str) -> Dict[str, Any]:
        pw_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
        with self._lock:
            row = self._conn.execute(
                "SELECT user_id, email, password_hash FROM users WHERE email = ?",
                (email.lower().strip(),),
            ).fetchone()
        if not row or row["password_hash"] != pw_hash:
            raise HTTPException(status_code=401, detail="Invalid email or password")
        return {
            "userId": row["user_id"],
            "email": row["email"],
            "token": f"dev-{row['user_id']}-{secrets.token_hex(8)}",
        }


store = LocalStore(DB_PATH)
ai_engine = VitalGuardAiEngine()

# Rolling live windows per user (fed by /internal/iot/ingest and /telemetry/batch)
live_telemetry_windows: Dict[str, Deque[Dict[str, Any]]] = defaultdict(lambda: deque(maxlen=60))
live_ecg_buffers: Dict[str, Deque[float]] = defaultdict(lambda: deque(maxlen=2500))
live_leads_off: Dict[str, bool] = defaultdict(lambda: False)


class ConnectionManager:
    def __init__(self) -> None:
        self.active: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.active.discard(ws)

    async def broadcast(self, event_type: str, data: Dict[str, Any]) -> None:
        if not self.active:
            return
        payload = json.dumps({"type": event_type, "data": data})
        dead: List[WebSocket] = []
        for ws in list(self.active):
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.active.discard(ws)


ws_manager = ConnectionManager()

app = FastAPI(title="VitalGuard Local AWS Cloud Mirror", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _resolve_user(x_user_id: Optional[str], authorization: Optional[str]) -> str:
    if x_user_id:
        return x_user_id
    if authorization and authorization.startswith("Bearer dev-"):
        parts = authorization.replace("Bearer ", "", 1).split("-")
        if len(parts) >= 3:
            return f"{parts[1]}-{parts[2]}" if parts[1] == "user" else parts[1]
    return "demo-user"


@app.get("/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "service": "vitalguard-local-cloud", "timestamp": time.time()}


@app.post("/auth/register")
def auth_register(body: Dict[str, Any]) -> Dict[str, Any]:
    email = str(body.get("email", "")).strip()
    password = str(body.get("password", ""))
    if not email or len(password) < 6:
        raise HTTPException(status_code=400, detail="Valid email and password (6+ chars) required")
    return store.register_user(email, password, str(body.get("fullName", "")))


@app.post("/auth/login")
def auth_login(body: Dict[str, Any]) -> Dict[str, Any]:
    return store.login_user(str(body.get("email", "")), str(body.get("password", "")))


@app.get("/profile")
def get_profile(
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    return store.get_user_field(_resolve_user(x_user_id, authorization), "profile_json")


@app.put("/profile")
def put_profile(
    body: Dict[str, Any],
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    store.set_user_field(_resolve_user(x_user_id, authorization), "profile_json", body)
    return body


@app.get("/thresholds")
def get_thresholds(
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    return store.get_user_field(_resolve_user(x_user_id, authorization), "thresholds_json")


@app.put("/thresholds")
async def put_thresholds(
    body: Dict[str, Any],
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    store.set_user_field(_resolve_user(x_user_id, authorization), "thresholds_json", body)
    await ws_manager.broadcast("config_updated", body)
    return body


@app.get("/measurements")
def get_measurements(
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    return {"items": store.list_measurements(_resolve_user(x_user_id, authorization))}


@app.post("/measurements", status_code=201)
def post_measurement(
    body: Dict[str, Any],
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    uid = _resolve_user(x_user_id, authorization)
    measured_at = str(body.get("measuredAt") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    item = {**body, "measuredAt": measured_at}
    store.put_measurement(uid, measured_at, item)
    return item


@app.delete("/measurements/{measured_at:path}")
def delete_measurement(
    measured_at: str,
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    store.delete_measurement(_resolve_user(x_user_id, authorization), measured_at)
    return {"deleted": measured_at}


@app.get("/sessions")
def get_sessions(
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    return {"items": store.list_sessions(_resolve_user(x_user_id, authorization))}


@app.post("/sessions", status_code=201)
def post_session(
    body: Dict[str, Any],
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    uid = _resolve_user(x_user_id, authorization)
    session_id = str(body.get("sessionId") or uuid.uuid4())
    created_at = str(body.get("createdAt") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    ecg_samples = body.get("ecgSamplesMv")
    meta = {k: v for k, v in body.items() if k != "ecgSamplesMv"}
    meta["sessionId"] = session_id
    meta["createdAt"] = created_at
    meta["ecgSampleCount"] = len(ecg_samples) if isinstance(ecg_samples, list) else 0
    store.put_session(uid, session_id, created_at, meta, ecg_samples if isinstance(ecg_samples, list) else None)
    return meta


@app.get("/sessions/{session_id}")
def get_session(
    session_id: str,
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    item = store.get_session(_resolve_user(x_user_id, authorization), session_id)
    if not item:
        raise HTTPException(status_code=404, detail="Session not found")
    return item


@app.get("/alerts")
def get_alerts(
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    return {"items": store.list_alerts(_resolve_user(x_user_id, authorization))}


@app.patch("/alerts/{alert_ts}/ack")
def ack_alert(
    alert_ts: str,
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    store.ack_alert(_resolve_user(x_user_id, authorization), alert_ts)
    return {"alertTs": alert_ts, "acknowledged": True}


@app.get("/telemetry/latest")
def get_latest_telemetry(
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    return store.get_user_field(_resolve_user(x_user_id, authorization), "latest_telemetry_json")


@app.post("/telemetry/batch")
async def post_telemetry_batch(
    body: Dict[str, Any],
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    uid = _resolve_user(x_user_id, authorization)
    records = body.get("telemetry", [])
    alerts = body.get("alerts", [])
    if records:
        for rec in records:
            live_telemetry_windows[uid].append(rec)
        store.set_user_field(uid, "latest_telemetry_json", records[-1])
        await ws_manager.broadcast("telemetry", records[-1])
    for alert in alerts:
        alert_ts = str(alert.get("timestamp") or time.time())
        store.put_alert(uid, alert_ts, alert)
        await ws_manager.broadcast("alert", alert)
    return {"ingestedTelemetry": len(records), "ingestedAlerts": len(alerts)}


@app.post("/ai/analyze")
async def post_ai_analyze(
    body: Dict[str, Any],
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    """Runs the full 3-layer hybrid AI pipeline (Risk + ECG Rhythm + Clinical Explainer)."""
    uid = _resolve_user(x_user_id, authorization)
    profile = body.get("profile") or store.get_user_field(uid, "profile_json")
    meas_list = store.list_measurements(uid)
    latest_measurement = body.get("latestMeasurement") or (meas_list[0] if meas_list else {})
    recent_alerts = body.get("recentAlerts") or store.list_alerts(uid)

    telemetry_window = body.get("telemetryWindow") or list(live_telemetry_windows[uid])
    if not telemetry_window:
        latest = store.get_user_field(uid, "latest_telemetry_json")
        if latest:
            telemetry_window = [latest]

    ecg_samples = body.get("ecgSamplesMv")
    if ecg_samples is None:
        ecg_samples = list(live_ecg_buffers[uid])
    ecg_sr = int(body.get("ecgSampleRateHz") or 250)
    leads_off = bool(body.get("leadsOff", live_leads_off[uid]))

    result = ai_engine.analyze(
        telemetry_window=telemetry_window,
        ecg_samples_mv=ecg_samples,
        ecg_sample_rate_hz=ecg_sr,
        leads_off=leads_off,
        profile=profile,
        latest_measurement=latest_measurement,
        recent_alerts=recent_alerts,
    )
    store.put_ai_prediction(uid, result["analyzedAt"], result)
    await ws_manager.broadcast("ai_insight", result)
    return result


@app.get("/ai/history")
def get_ai_history(
    x_user_id: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    return {"items": store.list_ai_predictions(_resolve_user(x_user_id, authorization))}


@app.post("/internal/iot/ingest")
async def internal_iot_ingest(body: Dict[str, Any]) -> Dict[str, Any]:
    """Mirrors AWS IoT Core Topic Rules when running firmware locally."""
    event_type = body.get("type", "telemetry")
    data = body.get("data", {})
    uid = str(data.get("userId", "demo-user"))

    if event_type == "telemetry":
        live_telemetry_windows[uid].append(data)
        store.set_user_field(uid, "latest_telemetry_json", data)
    elif event_type == "ecg":
        live_leads_off[uid] = bool(data.get("leadsOff", False))
        for sample in data.get("samplesMv") or []:
            live_ecg_buffers[uid].append(float(sample))
    elif event_type == "alert":
        alert_ts = str(data.get("timestamp") or time.time())
        store.put_alert(uid, alert_ts, data)

    await ws_manager.broadcast(event_type, data)
    return {"ok": True}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws_manager.connect(ws)
    # Push latest cached telemetry immediately on connect
    latest = store.get_user_field("demo-user", "latest_telemetry_json")
    if latest:
        await ws.send_text(json.dumps({"type": "telemetry", "data": latest}))
    try:
        while True:
            _ = await ws.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(ws)


# Serve the companion web viewer directly at /web if built
WEB_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "web"))
if os.path.isdir(WEB_DIR):
    app.mount("/web", StaticFiles(directory=WEB_DIR, html=True), name="web")

    @app.get("/")
    def root_index() -> Any:
        index_path = os.path.join(WEB_DIR, "index.html")
        if os.path.exists(index_path):
            return FileResponse(index_path)
        return {"service": "vitalguard-local-cloud", "docs": "/docs"}
