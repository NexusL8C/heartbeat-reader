import {
  AiAnalysisResult,
  AlertEvent,
  EcgChunk,
  SimulatorScenario,
  TelemetrySnapshot,
  ThresholdConfig,
  TransportMode,
} from '../types/health';
import { useHealthStore } from '../store/useHealthStore';
import { syntheticPqrstMv } from '../utils/ecgMath';
import { awsApi, CloudConfig } from './awsApi';
import { bleService } from './bleService';

class TransportManager {
  private ws: WebSocket | null = null;
  private demoTimer: ReturnType<typeof setInterval> | null = null;
  private bleSyncTimer: ReturnType<typeof setInterval> | null = null;
  private demoPhase = 0;
  private demoTick = 0;
  private lastAlertAt: Record<string, number> = {};

  getCloudConfig(): CloudConfig {
    const s = useHealthStore.getState();
    return {
      apiUrl: s.apiUrl,
      wsUrl: s.wsUrl,
      token: s.authToken,
      userId: s.userId,
    };
  }

  async start(mode?: TransportMode): Promise<void> {
    const store = useHealthStore.getState();
    const targetMode = mode ?? store.transportMode;
    store.setTransportMode(targetMode);
    await this.stopAll();

    if (targetMode === 'DEMO') {
      this.startDemoLoop();
      return;
    }

    if (targetMode === 'LOCAL_WS') {
      this.connectWebSocket(store.piWsUrl, 'Raspberry Pi (Local Wi-Fi)');
      return;
    }

    if (targetMode === 'AWS_CLOUD') {
      this.connectWebSocket(store.wsUrl, 'AWS Cloud Live Stream');
      this.pullCloudData().catch(() => {});
      return;
    }

    if (targetMode === 'BLE') {
      store.setConnectionStatus(
        bleService.isConnected() ? 'CONNECTED' : 'DISCONNECTED',
        bleService.isConnected() ? `BLE: ${store.connectedBleName}` : 'Pair VitalGuard-Pi in Settings'
      );
      this.startBleCloudSyncLoop();
    }
  }

  async stopAll(): Promise<void> {
    if (this.demoTimer) {
      clearInterval(this.demoTimer);
      this.demoTimer = null;
    }
    if (this.bleSyncTimer) {
      clearInterval(this.bleSyncTimer);
      this.bleSyncTimer = null;
    }
    if (this.ws) {
      try {
        this.ws.close();
      } catch {
        // ignore
      }
      this.ws = null;
    }
  }

  private connectWebSocket(url: string, label: string): void {
    const store = useHealthStore.getState();
    store.setConnectionStatus('CONNECTING', `Connecting to ${label}...`);

    try {
      const ws = new WebSocket(url);
      this.ws = ws;

      ws.onopen = () => {
        useHealthStore.getState().setConnectionStatus('CONNECTED', label);
      };

      ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(String(evt.data));
          const st = useHealthStore.getState();
          if (msg.type === 'telemetry' && msg.data) {
            st.ingestTelemetry(msg.data as TelemetrySnapshot, false);
          } else if (msg.type === 'ecg' && msg.data) {
            const chunk = msg.data as EcgChunk;
            st.ingestEcgSamples(chunk.samplesMv || [], Boolean(chunk.leadsOff));
          } else if (msg.type === 'alert' && msg.data) {
            st.ingestAlert(msg.data as AlertEvent, false);
          } else if (msg.type === 'ai_insight' && msg.data) {
            st.setAiAnalysis(msg.data as AiAnalysisResult);
          }
        } catch {
          // skip malformed frames
        }
      };

      ws.onerror = () => {
        useHealthStore.getState().setConnectionStatus('ERROR', `Cannot reach ${url}`);
      };

      ws.onclose = () => {
        if (this.ws === ws) {
          useHealthStore.getState().setConnectionStatus('DISCONNECTED', `Disconnected (${label})`);
        }
      };
    } catch {
      store.setConnectionStatus('ERROR', `Invalid WebSocket URL: ${url}`);
    }
  }

  async connectBleDevice(deviceId: string): Promise<void> {
    await this.stopAll();
    const store = useHealthStore.getState();
    store.setTransportMode('BLE');
    store.setConnectionStatus('CONNECTING', 'Connecting via Bluetooth...');

    const name = await bleService.connect(deviceId, {
      onTelemetry: (snap) => useHealthStore.getState().ingestTelemetry(snap, true),
      onEcg: (chunk) => useHealthStore.getState().ingestEcgSamples(chunk.samplesMv, chunk.leadsOff),
      onAlert: (alert) => useHealthStore.getState().ingestAlert(alert, true),
      onDisconnect: () => {
        useHealthStore.getState().setConnectionStatus('DISCONNECTED', 'BLE Disconnected', null);
      },
    });

    useHealthStore.getState().setConnectionStatus('CONNECTED', `BLE: ${name}`, name);
    // Sync user's personalized thresholds straight onto the Pi upon BLE connect
    await bleService.writeThresholds(useHealthStore.getState().thresholds);
    this.startBleCloudSyncLoop();
  }

  async disconnectBle(): Promise<void> {
    await bleService.disconnect();
    useHealthStore.getState().setConnectionStatus('DISCONNECTED', 'BLE Disconnected', null);
  }

  private startBleCloudSyncLoop(): void {
    if (this.bleSyncTimer) clearInterval(this.bleSyncTimer);
    // Mobile gateway: flush BLE-collected vitals & alerts up to AWS every 10 seconds
    this.bleSyncTimer = setInterval(async () => {
      const s = useHealthStore.getState();
      if (!s.pendingBleTelemetry.length && !s.pendingBleAlerts.length) return;
      try {
        await awsApi.uploadBleBatch(this.getCloudConfig(), s.pendingBleTelemetry, s.pendingBleAlerts);
        s.clearPendingBleQueue();
      } catch {
        // Offline — keep queued until phone regains connectivity
      }
    }, 10000);
  }

  async sendScenario(scenario: SimulatorScenario): Promise<void> {
    const store = useHealthStore.getState();
    store.setDemoScenario(scenario);
    this.lastAlertAt = {};
    if (this.ws && this.ws.readyState === WebSocket.OPEN && store.transportMode === 'LOCAL_WS') {
      this.ws.send(JSON.stringify({ command: 'set_scenario', scenario }));
    }
  }

  async pushThresholds(thresholds: ThresholdConfig): Promise<{ bleSynced: boolean; cloudSynced: boolean }> {
    let bleSynced = false;
    let cloudSynced = false;

    if (bleService.isConnected()) {
      bleSynced = await bleService.writeThresholds(thresholds);
    }

    if (this.ws && this.ws.readyState === WebSocket.OPEN && useHealthStore.getState().transportMode === 'LOCAL_WS') {
      this.ws.send(JSON.stringify({ command: 'update_config', config: thresholds }));
    }

    try {
      await awsApi.saveThresholds(this.getCloudConfig(), thresholds);
      cloudSynced = true;
    } catch {
      cloudSynced = false;
    }

    return { bleSynced, cloudSynced };
  }

  async pullCloudData(): Promise<boolean> {
    try {
      const cfg = this.getCloudConfig();
      const [profile, measurements, thresholds, sessions, alerts, aiHistory] = await Promise.all([
        awsApi.getProfile(cfg),
        awsApi.getMeasurements(cfg),
        awsApi.getThresholds(cfg),
        awsApi.getSessions(cfg),
        awsApi.getAlerts(cfg),
        awsApi.getAiHistory(cfg).catch(() => []),
      ]);

      const st = useHealthStore.getState();
      if (profile && profile.fullName) {
        st.setProfile({ ...st.profile, ...profile });
      }
      if (measurements.length) {
        st.setMeasurements(measurements);
      }
      if (thresholds && thresholds.maxBpm) {
        st.setThresholds({ ...st.thresholds, ...thresholds });
      }
      if (sessions.length) {
        st.setSessions(sessions);
      }
      if (alerts.length) {
        st.setAlerts(alerts);
      }
      if (aiHistory.length) {
        st.setAiHistory(aiHistory);
      }
      return true;
    } catch {
      return false;
    }
  }

  async runAiAnalysis(): Promise<AiAnalysisResult> {
    const st = useHealthStore.getState();
    st.setAiLoading(true);
    const windowData =
      st.recentTelemetryWindow.length > 0
        ? st.recentTelemetryWindow
        : st.latestTelemetry
        ? [st.latestTelemetry]
        : [];
    const ecgSamples = st.aiEcgBuffer.length > 0 ? st.aiEcgBuffer : st.ecgBuffer;

    try {
      const result = await awsApi.analyzeWithAi(this.getCloudConfig(), {
        telemetryWindow: windowData,
        ecgSamplesMv: ecgSamples,
        ecgSampleRateHz: 250,
        leadsOff: Boolean(st.latestTelemetry?.leadsOff),
        profile: st.profile,
        latestMeasurement: st.measurements[0] ?? null,
        recentAlerts: st.alerts.slice(0, 30),
      });
      st.setAiAnalysis(result);
      return result;
    } catch {
      // Offline preview fallback when running standalone Expo Demo Mode without AWS/Local server
      const latest = st.latestTelemetry;
      const bpm = latest?.bpm ?? 74;
      const spo2 = latest?.spo2 ?? 98.5;
      const temp = latest?.tempBodyC ?? 36.6;
      const resting = latest?.posture !== 'ACTIVE';

      let riskScore = 10;
      let predictedCondition = 'STABLE';
      const factors: string[] = [];

      if (bpm > 118 && spo2 < 92.5) {
        riskScore = 91;
        predictedCondition = 'SHOCK_ANAPHYLAXIS_RISK';
        factors.push(`Combined tachycardia (${bpm} BPM) and hypoxia (${spo2}%)`);
      } else if (spo2 < 93) {
        riskScore = 76;
        predictedCondition = 'RESPIRATORY_HYPOXIA_RISK';
        factors.push(`Reduced oxygen saturation (${spo2}%)`);
      } else if (temp >= 37.8) {
        riskScore = 68;
        predictedCondition = 'EARLY_FEBRILE_ONSET';
        factors.push(`Elevated body temperature (${temp}°C)`);
      } else if (resting && bpm > 105) {
        riskScore = 55;
        predictedCondition = 'EARLY_STRESS_TACHYCARDIA';
        factors.push(`Elevated resting HR (${bpm} BPM)`);
      } else if (bpm > 0 && bpm < 50) {
        riskScore = 62;
        predictedCondition = 'BRADYCARDIA_RISK';
        factors.push(`Low heart rate (${bpm} BPM)`);
      } else {
        factors.push('Vitals align with personal baseline');
      }

      if (st.profile.allergies.length > 0) {
        factors.push(`Allergy profile active: ${st.profile.allergies.join(', ')}`);
      }

      const riskLevel =
        riskScore >= 75 ? 'HIGH' : riskScore >= 50 ? 'ELEVATED' : riskScore >= 25 ? 'MODERATE' : 'LOW';

      const offlineResult: AiAnalysisResult = {
        analyzedAt: new Date().toISOString(),
        risk: {
          riskScore,
          riskLevel,
          predictedCondition,
          anomalyScore: Math.round((riskScore / 100) * 100) / 100,
          probabilities: { [predictedCondition]: 0.85 },
          topFactors: factors,
          modelBackend: 'offline-preview',
        },
        ecg: {
          rhythmClass: latest?.leadsOff ? 'LEADS_OFF' : 'NORMAL_SINUS',
          confidence: latest?.leadsOff ? 1.0 : 0.88,
          signalQuality: latest?.leadsOff ? 0 : 0.9,
          probabilities: {},
          modelBackend: 'offline-preview (connect AWS/Local cloud for full ML models)',
        },
        insight: {
          headline: `${riskLevel} Risk — ${predictedCondition.replace(/_/g, ' ')}`,
          summary: `Offline preview while cloud is unreachable. Current HR ${bpm} BPM, SpO2 ${spo2}%, Temp ${temp}°C. Connect to AWS Cloud or Local Server in Settings to run the full 3-layer ML + 1D-CNN + Bedrock pipeline.`,
          recommendations: [
            'Connect to AWS Cloud or Local Server for full ML deterioration & 1D-CNN ECG analysis.',
            'Keep sensors securely attached for at least 10 seconds before capturing a strip.',
          ],
          provider: 'offline-preview',
        },
        disclaimer:
          'AI wellness & early-risk estimation only — not a certified medical diagnosis. In an emergency, call 112.',
      };
      st.setAiAnalysis(offlineResult);
      return offlineResult;
    } finally {
      st.setAiLoading(false);
    }
  }

  /** Built-in realistic physiological simulator so the app works immediately out-of-the-box */
  private startDemoLoop(): void {
    const store = useHealthStore.getState();
    store.setConnectionStatus('CONNECTED', 'Built-in Sensor Simulator');
    this.demoTick = 0;

    // 100 ms tick: 25 ECG samples/tick (250 Hz); 1 Hz telemetry snapshot
    this.demoTimer = setInterval(() => {
      const st = useHealthStore.getState();
      const sc = st.demoScenario;
      const t = st.thresholds;
      this.demoTick += 1;

      const targets: Record<
        SimulatorScenario,
        { bpm: number; spo2: number; temp: number; posture: TelemetrySnapshot['posture']; leadsOff: boolean; fall: boolean }
      > = {
        NORMAL: { bpm: 74, spo2: 98.6, temp: 36.6, posture: 'UPRIGHT', leadsOff: false, fall: false },
        EXERCISE: { bpm: 134, spo2: 97.4, temp: 37.2, posture: 'ACTIVE', leadsOff: false, fall: false },
        FEVER: { bpm: 104, spo2: 96.3, temp: 39.1, posture: 'LYING', leadsOff: false, fall: false },
        ANAPHYLAXIS: { bpm: 138, spo2: 88.2, temp: 36.1, posture: 'UPRIGHT', leadsOff: false, fall: false },
        FALL: { bpm: 112, spo2: 96.8, temp: 36.6, posture: 'FALL_DETECTED', leadsOff: false, fall: true },
        BRADYCARDIA: { bpm: 43, spo2: 96.5, temp: 36.3, posture: 'LYING', leadsOff: false, fall: false },
        LEADS_OFF: { bpm: 74, spo2: 98.2, temp: 36.6, posture: 'UPRIGHT', leadsOff: true, fall: false },
      };

      const cfg = targets[sc];

      // 1. Generate 25 ECG samples @ 250 Hz
      const ecgBatch: number[] = [];
      for (let i = 0; i < 25; i++) {
        this.demoPhase = (this.demoPhase + cfg.bpm / 60 / 250) % 1;
        const val = cfg.leadsOff ? 0 : syntheticPqrstMv(this.demoPhase) + (Math.random() - 0.5) * 0.03;
        ecgBatch.push(val);
      }
      st.ingestEcgSamples(ecgBatch, cfg.leadsOff);

      // 2. Every 10 ticks (1.0 s), emit TelemetrySnapshot + evaluate personalized thresholds
      if (this.demoTick % 10 === 0) {
        const bpm = Math.round((cfg.bpm + (Math.random() - 0.5) * 2.6) * 10) / 10;
        const spo2 = Math.min(100, Math.round((cfg.spo2 + (Math.random() - 0.5) * 0.6) * 10) / 10);
        const temp = Math.round((cfg.temp + (Math.random() - 0.5) * 0.14) * 100) / 100;
        const nowSec = Date.now() / 1000;

        const alerts: string[] = [];
        const anaph = bpm > t.anaphylaxisBpm && spo2 < t.anaphylaxisSpo2;
        if (anaph) alerts.push('ANAPHYLAXIS');
        if (cfg.fall) alerts.push('FALL_DETECTED');
        if (spo2 < t.minSpo2) alerts.push('HYPOXIA');
        if (bpm > t.maxBpm) alerts.push('TACHYCARDIA');
        if (bpm < t.minBpm) alerts.push('BRADYCARDIA');
        if (temp >= t.highTempC) alerts.push('FEVER');
        if (temp <= t.lowTempC) alerts.push('HYPOTHERMIA');
        if (cfg.leadsOff) alerts.push('LEADS_OFF');

        const snap: TelemetrySnapshot = {
          deviceId: 'demo-simulator',
          timestamp: nowSec,
          bpm,
          bpmPpg: Math.round((bpm + (Math.random() - 0.5) * 1.2) * 10) / 10,
          bpmEcg: cfg.leadsOff ? 0 : bpm,
          spo2,
          hrvRmssd: cfg.leadsOff ? 0 : Math.round((38 + Math.random() * 14) * 10) / 10,
          tempBodyC: temp,
          tempAmbientC: 23.1,
          posture: cfg.posture,
          activityLevel: sc === 'EXERCISE' ? 0.42 : 0.04,
          motionArtifact: sc === 'EXERCISE',
          leadsOff: cfg.leadsOff,
          fingerPresent: true,
          fallDetected: cfg.fall,
          anaphylaxisAlert: anaph,
          alerts,
          scenario: sc,
        };
        st.ingestTelemetry(snap, false);

        const emitWithCooldown = (type: string, severity: AlertEvent['severity'], message: string) => {
          const prev = this.lastAlertAt[type] || 0;
          if (nowSec - prev >= 18) {
            this.lastAlertAt[type] = nowSec;
            st.ingestAlert({ type, severity, message, timestamp: nowSec, deviceId: 'demo-simulator' }, false);
          }
        };

        if (anaph) {
          emitWithCooldown('ANAPHYLAXIS', 'CRITICAL', `Suspected anaphylactic shock: ${bpm} BPM & SpO2 ${spo2}%`);
        } else if (cfg.fall) {
          emitWithCooldown('FALL_DETECTED', 'CRITICAL', 'Fall detected by MPU-6500 (impact + immobility).');
        } else if (temp >= t.highTempC) {
          emitWithCooldown('FEVER', 'HIGH', `High body temperature detected: ${temp}°C`);
        } else if (bpm < t.minBpm) {
          emitWithCooldown('BRADYCARDIA', 'HIGH', `Low heart rate detected: ${bpm} BPM`);
        } else if (cfg.leadsOff) {
          emitWithCooldown('LEADS_OFF', 'WARNING', 'AD8232 electrode disconnected. Check chest pads.');
        }
      }
    }, 100);
  }
}

export const transportManager = new TransportManager();
