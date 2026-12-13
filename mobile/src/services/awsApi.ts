import {
  AiAnalysisResult,
  AlertEvent,
  BodyMeasurement,
  MonitoringSession,
  TelemetrySnapshot,
  ThresholdConfig,
  UserProfile,
} from '../types/health';

export interface CloudConfig {
  apiUrl: string;
  wsUrl: string;
  token?: string | null;
  userId?: string;
}

class AwsApiService {
  private headers(cfg: CloudConfig): Record<string, string> {
    const h: Record<string, string> = {
      'Content-Type': 'application/json',
      'X-User-Id': cfg.userId || 'demo-user',
    };
    if (cfg.token) {
      h.Authorization = `Bearer ${cfg.token}`;
    }
    return h;
  }

  private async request<T>(cfg: CloudConfig, path: string, init: RequestInit = {}): Promise<T> {
    const base = cfg.apiUrl.replace(/\/$/, '');
    const res = await fetch(`${base}${path}`, {
      ...init,
      headers: {
        ...this.headers(cfg),
        ...(init.headers as Record<string, string> | undefined),
      },
    });
    if (!res.ok) {
      const errText = await res.text().catch(() => res.statusText);
      throw new Error(`API ${res.status}: ${errText}`);
    }
    return (await res.json()) as T;
  }

  async checkHealth(cfg: CloudConfig): Promise<boolean> {
    try {
      const data = await this.request<{ status: string }>(cfg, '/health');
      return data.status === 'ok';
    } catch {
      return false;
    }
  }

  async login(cfg: CloudConfig, email: string, password: string): Promise<{ userId: string; email: string; token: string }> {
    return this.request(cfg, '/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
  }

  async register(
    cfg: CloudConfig,
    email: string,
    password: string,
    fullName: string
  ): Promise<{ userId: string; email: string; token: string }> {
    return this.request(cfg, '/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password, fullName }),
    });
  }

  async getProfile(cfg: CloudConfig): Promise<Partial<UserProfile>> {
    return this.request(cfg, '/profile');
  }

  async saveProfile(cfg: CloudConfig, profile: UserProfile): Promise<UserProfile> {
    return this.request(cfg, '/profile', { method: 'PUT', body: JSON.stringify(profile) });
  }

  async getThresholds(cfg: CloudConfig): Promise<Partial<ThresholdConfig>> {
    return this.request(cfg, '/thresholds');
  }

  async saveThresholds(cfg: CloudConfig, thresholds: ThresholdConfig): Promise<ThresholdConfig> {
    return this.request(cfg, '/thresholds', { method: 'PUT', body: JSON.stringify(thresholds) });
  }

  async getMeasurements(cfg: CloudConfig): Promise<BodyMeasurement[]> {
    const res = await this.request<{ items: BodyMeasurement[] }>(cfg, '/measurements');
    return res.items || [];
  }

  async addMeasurement(cfg: CloudConfig, item: BodyMeasurement): Promise<BodyMeasurement> {
    return this.request(cfg, '/measurements', { method: 'POST', body: JSON.stringify(item) });
  }

  async deleteMeasurement(cfg: CloudConfig, measuredAt: string): Promise<void> {
    await this.request(cfg, `/measurements/${encodeURIComponent(measuredAt)}`, { method: 'DELETE' });
  }

  async getSessions(cfg: CloudConfig): Promise<MonitoringSession[]> {
    const res = await this.request<{ items: MonitoringSession[] }>(cfg, '/sessions');
    return res.items || [];
  }

  async saveSession(cfg: CloudConfig, session: MonitoringSession): Promise<MonitoringSession> {
    return this.request(cfg, '/sessions', { method: 'POST', body: JSON.stringify(session) });
  }

  async getAlerts(cfg: CloudConfig): Promise<AlertEvent[]> {
    const res = await this.request<{ items: AlertEvent[] }>(cfg, '/alerts');
    return res.items || [];
  }

  async ackAlert(cfg: CloudConfig, alertTs: string): Promise<void> {
    await this.request(cfg, `/alerts/${encodeURIComponent(alertTs)}/ack`, { method: 'PATCH' });
  }

  async uploadBleBatch(
    cfg: CloudConfig,
    telemetry: TelemetrySnapshot[],
    alerts: AlertEvent[]
  ): Promise<{ ingestedTelemetry: number; ingestedAlerts: number }> {
    return this.request(cfg, '/telemetry/batch', {
      method: 'POST',
      body: JSON.stringify({ telemetry, alerts }),
    });
  }

  async analyzeWithAi(
    cfg: CloudConfig,
    payload: {
      telemetryWindow: TelemetrySnapshot[];
      ecgSamplesMv: number[];
      ecgSampleRateHz?: number;
      leadsOff?: boolean;
      profile?: UserProfile;
      latestMeasurement?: BodyMeasurement | null;
      recentAlerts?: AlertEvent[];
    }
  ): Promise<AiAnalysisResult> {
    return this.request<AiAnalysisResult>(cfg, '/ai/analyze', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async getAiHistory(cfg: CloudConfig): Promise<AiAnalysisResult[]> {
    const res = await this.request<{ items: AiAnalysisResult[] }>(cfg, '/ai/history');
    return res.items || [];
  }
}

export const awsApi = new AwsApiService();
