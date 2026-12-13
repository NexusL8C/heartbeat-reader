# VitalGuard AWS Cloud Backend & Local Dev Server

This folder contains:
1. **`template.yaml` + `lambdas/`** — The real serverless **AWS Cloud** stack (IoT Core, Cognito, API Gateway HTTP + WebSocket, Lambda, DynamoDB, S3, SNS) configured for **`eu-central-1` (Frankfurt)**.
2. **`local_dev_server.py`** — A 100% local Python + SQLite mirror implementing the exact same REST API and WebSocket protocol so you can run, test, and present the entire system on your PC without waiting for AWS setup.

---

## Option A: Run Locally Right Now (Zero AWS Account Needed)

```powershell
# From the repository root:
.\.venv\Scripts\python.exe -m uvicorn cloud.local_dev_server:app --host 0.0.0.0 --port 8000
```

Then start the multi-sensor Raspberry Pi simulator in a second terminal:
```powershell
.\.venv\Scripts\python.exe -m firmware.main --simulate --scenario NORMAL
```

Both the **React Native phone app** (`mobile/`) and the **Web Viewer** (`web/`) will automatically receive live vitals, ECG waveforms, and alerts from `http://<your-pc-ip>:8000`!

---

## Option B: Deploy to Real AWS (`eu-central-1` Frankfurt)

### 1. Install AWS CLI & AWS SAM CLI
- Install **AWS CLI v2**: https://aws.amazon.com/cli/
- Install **AWS SAM CLI**: https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html

### 2. Configure Your AWS Credentials
```powershell
aws configure
# Region: eu-central-1
# Output format: json
```

### 3. Deploy the Entire Cloud Stack in One Command
```powershell
cd cloud
sam build
sam deploy --guided
```
When deployment finishes, SAM prints out:
- **`HttpApiUrl`** (e.g. `https://abc123.execute-api.eu-central-1.amazonaws.com`)
- **`WebSocketUrl`** (e.g. `wss://xyz789.execute-api.eu-central-1.amazonaws.com/prod`)
- **`CognitoUserPoolId`** & **`CognitoClientId`**

Copy those into `mobile/.env` and `web/config.js`!

### 4. Generate X.509 Certificates for Your Raspberry Pi Zero 2 W
1. Open **AWS Console → AWS IoT Core → Manage → All devices → Things → `vitalguard-pi-01`**.
2. Create and download:
   - Device certificate → save to `firmware/certs/device.pem.crt`
   - Private key → save to `firmware/certs/private.pem.key`
   - Amazon Root CA 1 → save to `firmware/certs/AmazonRootCA1.pem`
3. Attach policy `vitalguard-health-monitor-device-policy` to the certificate.
4. Copy your **IoT Device Data Endpoint** (under *IoT Core → Settings*) into `firmware/config.yaml` under `transport.aws_iot.endpoint`, and set `transport.aws_iot.enabled: true`.
