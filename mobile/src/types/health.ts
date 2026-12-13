export type BiologicalSex = 'male' | 'female';
export type PostureState = 'UPRIGHT' | 'LYING' | 'ACTIVE' | 'FALL_DETECTED';
export type TransportMode = 'DEMO' | 'LOCAL_WS' | 'AWS_CLOUD' | 'BLE';
export type SimulatorScenario =
  | 'NORMAL'
  | 'EXERCISE'
  | 'FEVER'
  | 'ANAPHYLAXIS'
  | 'FALL'
  | 'BRADYCARDIA'
  | 'LEADS_OFF';

export interface TelemetrySnapshot {
  deviceId: string;
  timestamp: number;
  bpm: number;
  bpmPpg: number;
  bpmEcg: number;
  spo2: number;
  hrvRmssd: number;
  tempBodyC: number | null;
  tempAmbientC: number | null;
  posture: PostureState;
  activityLevel: number;
  motionArtifact: boolean;
  leadsOff: boolean;
  fingerPresent: boolean;
  fallDetected: boolean;
  anaphylaxisAlert: boolean;
  alerts: string[];
  scenario: string;
}

export interface EcgChunk {
  deviceId: string;
  timestamp: number;
  sampleRateHz: number;
  leadsOff: boolean;
  samplesMv: number[];
  rPeakIndices?: number[];
}

export interface AlertEvent {
  type: string;
  severity: 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'WARNING' | string;
  message: string;
  timestamp: number;
  deviceId?: string;
  alertTs?: string;
  acknowledged?: boolean;
  vitals?: Record<string, unknown>;
}

export interface EmergencyContact {
  name: string;
  phone: string;
  relation: string;
}

export interface UserProfile {
  fullName: string;
  dateOfBirth: string; // YYYY-MM-DD
  sex: BiologicalSex;
  bloodType: string;
  allergies: string[];
  conditions: string[];
  medications: string[];
  emergencyContacts: EmergencyContact[];
}

export interface BodyMeasurement {
  measuredAt: string; // ISO 8601
  heightCm: number;
  weightKg: number;
  waistCm?: number;
  chestCm?: number;
  neckCm?: number;
  hipCm?: number;
  restingHr?: number;
  systolicBp?: number;
  diastolicBp?: number;
  notes?: string;
}

export interface DerivedBodyMetrics {
  ageYears: number | null;
  bmi: number;
  bmiCategory: 'Underweight' | 'Normal' | 'Overweight' | 'Obese';
  whtr: number | null;
  whtrRisk: 'Healthy' | 'Elevated' | 'High' | null;
  bodyFatPct: number | null;
  bmrKcal: number | null;
  estimatedMaxHr: number | null;
  tanakaMaxHr: number | null;
}

export interface ThresholdConfig {
  autoPersonalize: boolean;
  minBpm: number;
  maxBpm: number;
  minSpo2: number;
  lowTempC: number;
  highTempC: number;
  anaphylaxisBpm: number;
  anaphylaxisSpo2: number;
  fallGThreshold: number;
  tempCalibrationOffsetC: number;
}

export interface MonitoringSession {
  sessionId: string;
  createdAt: string;
  durationSec: number;
  avgBpm: number;
  minBpm: number;
  maxBpm: number;
  avgSpo2: number;
  minSpo2: number;
  avgTempC: number | null;
  maxTempC: number | null;
  alertCount: number;
  transportMode: TransportMode;
  ecgSampleCount?: number;
  ecgSamplesMv?: number[];
  syncedToCloud?: boolean;
}

export interface BleDeviceInfo {
  id: string;
  name: string;
  rssi: number | null;
}
