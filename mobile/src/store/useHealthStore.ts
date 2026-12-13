import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';
import {
  AiAnalysisResult,
  AlertEvent,
  BodyMeasurement,
  MonitoringSession,
  SimulatorScenario,
  TelemetrySnapshot,
  ThresholdConfig,
  TransportMode,
  UserProfile,
} from '../types/health';
import { DEFAULT_THRESHOLDS, derivePersonalizedThresholds } from '../utils/thresholdDefaults';

const MAX_ECG_BUFFER = 625; // 2.5 seconds at 250 Hz (live display)
const MAX_AI_ECG_BUFFER = 2500; // 10 seconds at 250 Hz (1D-CNN / rhythm classifier window)
const MAX_BPM_HISTORY = 45;

export interface RecordingBuffer {
  startedAtMs: number;
  bpmValues: number[];
  spo2Values: number[];
  tempValues: number[];
  ecgSamples: number[];
  alertCount: number;
}

interface HealthState {
  // Persisted user data
  profile: UserProfile;
  measurements: BodyMeasurement[];
  thresholds: ThresholdConfig;
  sessions: MonitoringSession[];
  alerts: AlertEvent[];

  // Cloud / Transport settings
  transportMode: TransportMode;
  apiUrl: string;
  wsUrl: string;
  piWsUrl: string;
  includeGpsInSms: boolean;
  authEmail: string | null;
  authToken: string | null;
  userId: string;
  pendingBleTelemetry: TelemetrySnapshot[];
  pendingBleAlerts: AlertEvent[];

  // Live ephemeral state
  connectionState: 'DISCONNECTED' | 'CONNECTING' | 'CONNECTED' | 'ERROR';
  connectionLabel: string;
  connectedBleName: string | null;
  demoScenario: SimulatorScenario;
  latestTelemetry: TelemetrySnapshot | null;
  recentTelemetryWindow: TelemetrySnapshot[];
  ecgBuffer: number[];
  aiEcgBuffer: number[];
  ecgPaused: boolean;
  bpmHistory: Array<{ time: string; bpm: number }>;
  isRecording: boolean;
  recordingBuf: RecordingBuffer | null;
  activeEmergencyAlert: AlertEvent | null;
  latestAiAnalysis: AiAnalysisResult | null;
  aiHistory: AiAnalysisResult[];
  aiLoading: boolean;

  // Actions
  setProfile: (profile: UserProfile) => void;
  addMeasurement: (m: BodyMeasurement) => void;
  deleteMeasurement: (measuredAt: string) => void;
  setMeasurements: (list: BodyMeasurement[]) => void;
  setThresholds: (t: ThresholdConfig) => void;
  recalcPersonalizedThresholds: () => ThresholdConfig;
  setTransportMode: (mode: TransportMode) => void;
  setCloudUrls: (apiUrl: string, wsUrl: string, piWsUrl: string) => void;
  setIncludeGpsInSms: (val: boolean) => void;
  setAuth: (email: string | null, token: string | null, userId?: string) => void;
  setConnectionStatus: (state: HealthState['connectionState'], label: string, bleName?: string | null) => void;
  setDemoScenario: (s: SimulatorScenario) => void;
  toggleEcgPaused: () => void;

  // Live ingestion
  ingestTelemetry: (snap: TelemetrySnapshot, fromBle?: boolean) => void;
  ingestEcgSamples: (samplesMv: number[], leadsOff: boolean) => void;
  ingestAlert: (alert: AlertEvent, fromBle?: boolean) => void;
  acknowledgeAlert: (alertTs: string) => void;
  dismissEmergencyModal: () => void;
  triggerManualSos: () => void;

  // Session recording
  startRecording: () => void;
  stopAndSaveRecording: () => MonitoringSession | null;
  setSessions: (sessions: MonitoringSession[]) => void;
  setAlerts: (alerts: AlertEvent[]) => void;
  setAiAnalysis: (result: AiAnalysisResult) => void;
  setAiHistory: (items: AiAnalysisResult[]) => void;
  setAiLoading: (loading: boolean) => void;
  clearPendingBleQueue: () => void;
}

const INITIAL_PROFILE: UserProfile = {
  fullName: 'Alex Popescu',
  dateOfBirth: '2002-05-14',
  sex: 'male',
  bloodType: 'O+',
  allergies: ['Peanuts', 'Bee venom'],
  conditions: ['History of allergic reactions'],
  medications: ['EpiPen 0.3mg'],
  emergencyContacts: [
    { name: 'Emergency 112', phone: '112', relation: 'Emergency Services' },
    { name: 'Maria Popescu', phone: '+40721000000', relation: 'Family' },
  ],
};

const INITIAL_MEASUREMENTS: BodyMeasurement[] = [
  {
    measuredAt: '2026-12-01T09:00:00Z',
    heightCm: 178,
    weightKg: 74.9,
    waistCm: 81,
    chestCm: 98.5,
    neckCm: 38,
    hipCm: 95.5,
    restingHr: 66,
    notes: 'Monthly check-in',
  },
  {
    measuredAt: '2026-11-15T09:00:00Z',
    heightCm: 178,
    weightKg: 75.8,
    waistCm: 82,
    chestCm: 98,
    neckCm: 38,
    hipCm: 96,
    restingHr: 68,
    notes: 'Baseline measurement',
  },
];

export const useHealthStore = create<HealthState>()(
  persist(
    (set, get) => ({
      profile: INITIAL_PROFILE,
      measurements: INITIAL_MEASUREMENTS,
      thresholds: DEFAULT_THRESHOLDS,
      sessions: [],
      alerts: [],

      transportMode: 'DEMO',
      apiUrl: process.env.EXPO_PUBLIC_API_URL || 'http://192.168.1.100:8000',
      wsUrl: process.env.EXPO_PUBLIC_WS_URL || 'ws://192.168.1.100:8000/ws',
      piWsUrl: process.env.EXPO_PUBLIC_PI_WS_URL || 'ws://192.168.1.100:8765',
      includeGpsInSms: true,
      authEmail: 'demo@vitalguard.local',
      authToken: null,
      userId: 'demo-user',
      pendingBleTelemetry: [],
      pendingBleAlerts: [],

      connectionState: 'DISCONNECTED',
      connectionLabel: 'Not connected',
      connectedBleName: null,
      demoScenario: 'NORMAL',
      latestTelemetry: null,
      recentTelemetryWindow: [],
      ecgBuffer: new Array(300).fill(0),
      aiEcgBuffer: [],
      ecgPaused: false,
      bpmHistory: [],
      isRecording: false,
      recordingBuf: null,
      activeEmergencyAlert: null,
      latestAiAnalysis: null,
      aiHistory: [],
      aiLoading: false,

      setProfile: (profile) => {
        set({ profile });
        if (get().thresholds.autoPersonalize) {
          get().recalcPersonalizedThresholds();
        }
      },

      addMeasurement: (m) => {
        const next = [m, ...get().measurements.filter((x) => x.measuredAt !== m.measuredAt)].sort((a, b) =>
          b.measuredAt.localeCompare(a.measuredAt)
        );
        set({ measurements: next });
        if (get().thresholds.autoPersonalize) {
          get().recalcPersonalizedThresholds();
        }
      },

      deleteMeasurement: (measuredAt) => {
        set({ measurements: get().measurements.filter((m) => m.measuredAt !== measuredAt) });
      },

      setMeasurements: (list) => set({ measurements: list }),

      setThresholds: (t) => set({ thresholds: t }),

      recalcPersonalizedThresholds: () => {
        const latest = get().measurements[0] ?? null;
        const derived = derivePersonalizedThresholds(get().profile, latest, get().thresholds);
        set({ thresholds: derived });
        return derived;
      },

      setTransportMode: (transportMode) => set({ transportMode }),

      setCloudUrls: (apiUrl, wsUrl, piWsUrl) => set({ apiUrl, wsUrl, piWsUrl }),

      setIncludeGpsInSms: (includeGpsInSms) => set({ includeGpsInSms }),

      setAuth: (authEmail, authToken, userId) =>
        set({ authEmail, authToken, userId: userId || get().userId }),

      setConnectionStatus: (connectionState, connectionLabel, bleName) =>
        set({
          connectionState,
          connectionLabel,
          connectedBleName: bleName !== undefined ? bleName : get().connectedBleName,
        }),

      setDemoScenario: (demoScenario) => set({ demoScenario }),

      toggleEcgPaused: () => set((s) => ({ ecgPaused: !s.ecgPaused })),

      ingestTelemetry: (snap, fromBle = false) => {
        const now = new Date();
        const timeStr = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(
          2,
          '0'
        )}:${String(now.getSeconds()).padStart(2, '0')}`;

        set((state) => {
          const nextHistory = [...state.bpmHistory, { time: timeStr, bpm: snap.bpm }].slice(-MAX_BPM_HISTORY);
          let nextRec = state.recordingBuf;
          if (state.isRecording && nextRec) {
            nextRec = {
              ...nextRec,
              bpmValues: snap.bpm > 0 ? [...nextRec.bpmValues, snap.bpm] : nextRec.bpmValues,
              spo2Values: snap.spo2 > 0 ? [...nextRec.spo2Values, snap.spo2] : nextRec.spo2Values,
              tempValues:
                snap.tempBodyC !== null ? [...nextRec.tempValues, snap.tempBodyC] : nextRec.tempValues,
            };
          }

          const nextPendingBle = fromBle
            ? [...state.pendingBleTelemetry, snap].slice(-60)
            : state.pendingBleTelemetry;

          return {
            latestTelemetry: snap,
            recentTelemetryWindow: [...state.recentTelemetryWindow, snap].slice(-30),
            bpmHistory: nextHistory,
            recordingBuf: nextRec,
            pendingBleTelemetry: nextPendingBle,
          };
        });
      },

      ingestEcgSamples: (samplesMv, leadsOff) => {
        if (get().ecgPaused) return;
        set((state) => {
          const incoming = leadsOff ? new Array(samplesMv.length || 25).fill(0) : samplesMv;
          const combined = [...state.ecgBuffer, ...incoming];
          const trimmed =
            combined.length > MAX_ECG_BUFFER ? combined.slice(combined.length - MAX_ECG_BUFFER) : combined;

          const aiCombined = leadsOff ? [] : [...state.aiEcgBuffer, ...incoming];
          const aiTrimmed =
            aiCombined.length > MAX_AI_ECG_BUFFER
              ? aiCombined.slice(aiCombined.length - MAX_AI_ECG_BUFFER)
              : aiCombined;

          let nextRec = state.recordingBuf;
          if (state.isRecording && nextRec && !leadsOff) {
            // Store up to ~15 seconds of ECG per session (3750 samples)
            const mergedEcg = [...nextRec.ecgSamples, ...incoming].slice(-3750);
            nextRec = { ...nextRec, ecgSamples: mergedEcg };
          }
          return { ecgBuffer: trimmed, aiEcgBuffer: aiTrimmed, recordingBuf: nextRec };
        });
      },

      ingestAlert: (alert, fromBle = false) => {
        const alertTs = alert.alertTs || String(alert.timestamp || Date.now() / 1000);
        const enriched: AlertEvent = { ...alert, alertTs, acknowledged: alert.acknowledged ?? false };

        set((state) => {
          const alreadyExists = state.alerts.some((a) => a.alertTs === alertTs && a.type === alert.type);
          const nextAlerts = alreadyExists ? state.alerts : [enriched, ...state.alerts].slice(0, 100);
          const shouldOpenEmergency =
            !alreadyExists &&
            (alert.severity === 'CRITICAL' || alert.type === 'FALL_DETECTED' || alert.type === 'ANAPHYLAXIS');

          let nextRec = state.recordingBuf;
          if (state.isRecording && nextRec && !alreadyExists) {
            nextRec = { ...nextRec, alertCount: nextRec.alertCount + 1 };
          }

          return {
            alerts: nextAlerts,
            recordingBuf: nextRec,
            activeEmergencyAlert: shouldOpenEmergency ? enriched : state.activeEmergencyAlert,
            pendingBleAlerts: fromBle ? [...state.pendingBleAlerts, enriched].slice(-30) : state.pendingBleAlerts,
          };
        });
      },

      acknowledgeAlert: (alertTs) =>
        set((state) => ({
          alerts: state.alerts.map((a) => (a.alertTs === alertTs ? { ...a, acknowledged: true } : a)),
        })),

      dismissEmergencyModal: () => set({ activeEmergencyAlert: null }),

      triggerManualSos: () =>
        set({
          activeEmergencyAlert: {
            type: 'MANUAL_SOS',
            severity: 'CRITICAL',
            message: 'Manual SOS emergency alert activated by user.',
            timestamp: Date.now() / 1000,
          },
        }),

      startRecording: () =>
        set({
          isRecording: true,
          recordingBuf: {
            startedAtMs: Date.now(),
            bpmValues: [],
            spo2Values: [],
            tempValues: [],
            ecgSamples: [],
            alertCount: 0,
          },
        }),

      stopAndSaveRecording: () => {
        const state = get();
        const rec = state.recordingBuf;
        set({ isRecording: false, recordingBuf: null });
        if (!rec) return null;

        const avg = (arr: number[]) =>
          arr.length ? Math.round((arr.reduce((a, b) => a + b, 0) / arr.length) * 10) / 10 : 0;

        const bpmArr = rec.bpmValues.length ? rec.bpmValues : [state.latestTelemetry?.bpm || 0];
        const spo2Arr = rec.spo2Values.length ? rec.spo2Values : [state.latestTelemetry?.spo2 || 0];

        const session: MonitoringSession = {
          sessionId: `sess-${Date.now()}`,
          createdAt: new Date(rec.startedAtMs).toISOString(),
          durationSec: Math.max(1, Math.round((Date.now() - rec.startedAtMs) / 1000)),
          avgBpm: avg(bpmArr),
          minBpm: Math.round(Math.min(...bpmArr) * 10) / 10,
          maxBpm: Math.round(Math.max(...bpmArr) * 10) / 10,
          avgSpo2: avg(spo2Arr),
          minSpo2: Math.round(Math.min(...spo2Arr) * 10) / 10,
          avgTempC: rec.tempValues.length ? avg(rec.tempValues) : state.latestTelemetry?.tempBodyC ?? null,
          maxTempC: rec.tempValues.length
            ? Math.round(Math.max(...rec.tempValues) * 10) / 10
            : state.latestTelemetry?.tempBodyC ?? null,
          alertCount: rec.alertCount,
          transportMode: state.transportMode,
          ecgSampleCount: rec.ecgSamples.length,
          ecgSamplesMv: rec.ecgSamples,
          syncedToCloud: false,
        };

        set({ sessions: [session, ...state.sessions].slice(0, 50) });
        return session;
      },

      setSessions: (sessions) => set({ sessions }),
      setAlerts: (alerts) => set({ alerts }),
      setAiAnalysis: (result) =>
        set((state) => ({
          latestAiAnalysis: result,
          aiHistory: [result, ...state.aiHistory.filter((x) => x.analyzedAt !== result.analyzedAt)].slice(0, 25),
        })),
      setAiHistory: (aiHistory) =>
        set({
          aiHistory,
          latestAiAnalysis: aiHistory[0] ?? get().latestAiAnalysis,
        }),
      setAiLoading: (aiLoading) => set({ aiLoading }),
      clearPendingBleQueue: () => set({ pendingBleTelemetry: [], pendingBleAlerts: [] }),
    }),
    {
      name: 'vitalguard-storage-v1',
      storage: createJSONStorage(() => AsyncStorage),
      partialize: (state) => ({
        profile: state.profile,
        measurements: state.measurements,
        thresholds: state.thresholds,
        sessions: state.sessions.map((s) => ({
          ...s,
          // Keep compact ECG slice in local storage (last 600 samples = 2.4s strip)
          ecgSamplesMv: s.ecgSamplesMv ? s.ecgSamplesMv.slice(-600) : undefined,
        })),
        alerts: state.alerts,
        transportMode: state.transportMode,
        apiUrl: state.apiUrl,
        wsUrl: state.wsUrl,
        piWsUrl: state.piWsUrl,
        includeGpsInSms: state.includeGpsInSms,
        authEmail: state.authEmail,
        authToken: state.authToken,
        userId: state.userId,
      }),
    }
  )
);
