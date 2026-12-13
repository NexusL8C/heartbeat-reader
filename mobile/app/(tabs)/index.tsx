import React from 'react';
import { Alert, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { AiInsightsCard } from '../../src/components/AiInsightsCard';
import { EcgWaveformChart } from '../../src/components/EcgWaveformChart';
import { TrendMiniChart } from '../../src/components/TrendMiniChart';
import { VitalCard } from '../../src/components/VitalCard';
import { awsApi } from '../../src/services/awsApi';
import { transportManager } from '../../src/services/transportManager';
import { useHealthStore } from '../../src/store/useHealthStore';
import { SimulatorScenario, TransportMode } from '../../src/types/health';

const MODES: Array<{ key: TransportMode; label: string }> = [
  { key: 'DEMO', label: 'Demo' },
  { key: 'BLE', label: 'Bluetooth' },
  { key: 'LOCAL_WS', label: 'Pi Wi-Fi' },
  { key: 'AWS_CLOUD', label: 'AWS Cloud' },
];

const SCENARIOS: SimulatorScenario[] = [
  'NORMAL',
  'EXERCISE',
  'FEVER',
  'ANAPHYLAXIS',
  'FALL',
  'BRADYCARDIA',
  'LEADS_OFF',
];

export default function LiveMonitorScreen() {
  const transportMode = useHealthStore((s) => s.transportMode);
  const connectionState = useHealthStore((s) => s.connectionState);
  const connectionLabel = useHealthStore((s) => s.connectionLabel);
  const demoScenario = useHealthStore((s) => s.demoScenario);
  const latest = useHealthStore((s) => s.latestTelemetry);
  const ecgBuffer = useHealthStore((s) => s.ecgBuffer);
  const ecgPaused = useHealthStore((s) => s.ecgPaused);
  const toggleEcgPaused = useHealthStore((s) => s.toggleEcgPaused);
  const bpmHistory = useHealthStore((s) => s.bpmHistory);
  const thresholds = useHealthStore((s) => s.thresholds);
  const isRecording = useHealthStore((s) => s.isRecording);
  const startRecording = useHealthStore((s) => s.startRecording);
  const stopAndSaveRecording = useHealthStore((s) => s.stopAndSaveRecording);
  const triggerManualSos = useHealthStore((s) => s.triggerManualSos);

  const handleToggleRecord = async () => {
    if (!isRecording) {
      startRecording();
      return;
    }
    const saved = stopAndSaveRecording();
    if (saved) {
      try {
        await awsApi.saveSession(transportManager.getCloudConfig(), saved);
        Alert.alert('Session Saved', `Recorded ${saved.durationSec}s session and synced to cloud.`);
      } catch {
        Alert.alert('Session Saved Locally', `Recorded ${saved.durationSec}s session (view in History tab).`);
      }
    }
  };

  const bpmStatus =
    !latest || latest.bpm === 0
      ? 'normal'
      : latest.anaphylaxisAlert || latest.bpm > thresholds.maxBpm + 15 || latest.bpm < thresholds.minBpm
      ? 'critical'
      : latest.bpm > thresholds.maxBpm
      ? 'warning'
      : 'normal';

  const spo2Status =
    !latest || latest.spo2 === 0
      ? 'normal'
      : latest.spo2 < thresholds.minSpo2
      ? 'critical'
      : latest.spo2 < 95
      ? 'warning'
      : 'normal';

  const tempStatus =
    !latest || latest.tempBodyC === null
      ? 'normal'
      : latest.tempBodyC >= thresholds.highTempC || latest.tempBodyC <= thresholds.lowTempC
      ? 'critical'
      : latest.tempBodyC >= 37.5
      ? 'warning'
      : 'normal';

  const postureStatus = latest?.fallDetected ? 'critical' : latest?.motionArtifact ? 'warning' : 'normal';

  const connDotColor =
    connectionState === 'CONNECTED'
      ? '#10b981'
      : connectionState === 'CONNECTING'
      ? '#f59e0b'
      : '#ef4444';

  return (
    <ScrollView style={styles.screen} contentContainerStyle={styles.content}>
      {/* Transport Switcher */}
      <View style={styles.modeRow}>
        {MODES.map((m) => {
          const active = transportMode === m.key;
          return (
            <Pressable
              key={m.key}
              style={[styles.modePill, active && styles.modePillActive]}
              onPress={() => transportManager.start(m.key)}
            >
              <Text style={[styles.modePillText, active && styles.modePillTextActive]}>{m.label}</Text>
            </Pressable>
          );
        })}
      </View>

      {/* Connection Status Bar */}
      <View style={styles.statusBar}>
        <View style={styles.statusLeft}>
          <View style={[styles.statusDot, { backgroundColor: connDotColor }]} />
          <Text style={styles.statusText}>{connectionLabel}</Text>
        </View>
        <Pressable style={styles.sosBtn} onPress={triggerManualSos}>
          <Text style={styles.sosText}>SOS</Text>
        </Pressable>
      </View>

      {/* Active Clinical Alert Banner */}
      {latest && latest.alerts.length > 0 && (
        <View style={styles.alertBanner}>
          <Text style={styles.alertBannerTitle}>ACTIVE ALERTS: {latest.alerts.join(' · ')}</Text>
          {latest.anaphylaxisAlert && (
            <Text style={styles.alertBannerSub}>Suspected Anaphylactic Shock — Tachycardia + Hypoxia</Text>
          )}
        </View>
      )}

      {/* Simulator Scenario Selector (Demo / Local Pi Simulator) */}
      {(transportMode === 'DEMO' || transportMode === 'LOCAL_WS') && (
        <View style={styles.scenarioBox}>
          <Text style={styles.scenarioLabel}>SIMULATOR SCENARIOS (DEMO / TESTING)</Text>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.scenarioRow}>
            {SCENARIOS.map((sc) => {
              const active = demoScenario === sc;
              return (
                <Pressable
                  key={sc}
                  style={[styles.scenarioChip, active && styles.scenarioChipActive]}
                  onPress={() => transportManager.sendScenario(sc)}
                >
                  <Text style={[styles.scenarioChipText, active && styles.scenarioChipTextActive]}>{sc}</Text>
                </Pressable>
              );
            })}
          </ScrollView>
        </View>
      )}

      {/* 4 Multi-Sensor Vitals Cards */}
      <View style={styles.grid}>
        <VitalCard
          label="Heart Rate"
          value={latest ? `${latest.bpm}` : '--'}
          unit="BPM"
          subtitle={
            latest ? `PPG ${latest.bpmPpg} · ECG ${latest.bpmEcg || '--'} · Limit ${thresholds.minBpm}-${thresholds.maxBpm}` : 'MAX30100 + AD8232'
          }
          accentColor="#fb7185"
          status={bpmStatus}
        />
        <VitalCard
          label="Oxygen (SpO2)"
          value={latest ? `${latest.spo2}` : '--'}
          unit="%"
          subtitle={latest ? (latest.fingerPresent ? `Min threshold ${thresholds.minSpo2}%` : 'Place finger on MAX30100') : 'MAX30100'}
          accentColor="#38bdf8"
          status={spo2Status}
        />
        <VitalCard
          label="Body Temp"
          value={latest?.tempBodyC !== null && latest?.tempBodyC !== undefined ? `${latest.tempBodyC.toFixed(1)}` : '--'}
          unit="°C"
          subtitle={latest?.tempAmbientC !== null && latest?.tempAmbientC !== undefined ? `Ambient ${latest.tempAmbientC.toFixed(1)}°C (MLX90614)` : 'MLX90614 IR'}
          accentColor="#fbbf24"
          status={tempStatus}
        />
        <VitalCard
          label="Posture / IMU"
          value={latest ? latest.posture.replace('_', ' ') : '--'}
          subtitle={
            latest
              ? latest.motionArtifact
                ? 'High motion (artifact flag)'
                : `Activity ${latest.activityLevel.toFixed(2)}g (MPU-6500)`
              : 'MPU-6500 6-Axis'
          }
          accentColor={latest?.fallDetected ? '#ef4444' : '#a78bfa'}
          status={postureStatus}
        />
      </View>

      {/* Live ECG Strip Viewer */}
      <EcgWaveformChart
        samplesMv={ecgBuffer}
        leadsOff={Boolean(latest?.leadsOff)}
        bpmEcg={latest?.bpmEcg || 0}
        hrvRmssd={latest?.hrvRmssd || 0}
        paused={ecgPaused}
      />

      {/* ECG & Session Controls */}
      <View style={styles.controlsRow}>
        <Pressable style={styles.secondaryBtn} onPress={toggleEcgPaused}>
          <Text style={styles.secondaryBtnText}>{ecgPaused ? 'Resume ECG' : 'Freeze ECG'}</Text>
        </Pressable>
        <Pressable
          style={[styles.recordBtn, isRecording && styles.recordBtnActive]}
          onPress={handleToggleRecord}
        >
          <Text style={styles.recordBtnText}>
            {isRecording ? 'Stop & Save Session' : 'Record Session'}
          </Text>
        </Pressable>
      </View>

      {/* 3-Layer Cloud AI Early Risk & ECG Rhythm Panel */}
      <AiInsightsCard />

      {/* Real-time BPM History Chart */}
      <TrendMiniChart
        title="Real-Time Heart Rate Timeline"
        values={bpmHistory.map((p) => p.bpm)}
        color="#fb7185"
        unit=" BPM"
      />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#0b1120' },
  content: { padding: 14, paddingBottom: 32 },
  modeRow: { flexDirection: 'row', gap: 6, marginBottom: 10 },
  modePill: {
    flex: 1,
    paddingVertical: 8,
    borderRadius: 10,
    backgroundColor: '#111827',
    borderWidth: 1,
    borderColor: '#1f2937',
    alignItems: 'center',
  },
  modePillActive: { backgroundColor: '#064e3b', borderColor: '#10b981' },
  modePillText: { color: '#94a3b8', fontSize: 12, fontWeight: '700' },
  modePillTextActive: { color: '#ecfdf5' },
  statusBar: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    backgroundColor: '#111827',
    paddingHorizontal: 12,
    paddingVertical: 9,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#1f2937',
    marginBottom: 12,
  },
  statusLeft: { flexDirection: 'row', alignItems: 'center', gap: 8, flex: 1 },
  statusDot: { width: 9, height: 9, borderRadius: 5 },
  statusText: { color: '#cbd5e1', fontSize: 12, fontWeight: '600' },
  sosBtn: {
    backgroundColor: '#dc2626',
    paddingHorizontal: 14,
    paddingVertical: 6,
    borderRadius: 8,
  },
  sosText: { color: '#ffffff', fontSize: 12, fontWeight: '900', letterSpacing: 1 },
  alertBanner: {
    backgroundColor: '#7f1d1d',
    borderColor: '#ef4444',
    borderWidth: 1,
    borderRadius: 12,
    padding: 12,
    marginBottom: 12,
  },
  alertBannerTitle: { color: '#fef2f2', fontSize: 13, fontWeight: '800' },
  alertBannerSub: { color: '#fecaca', fontSize: 12, marginTop: 2 },
  scenarioBox: { marginBottom: 12 },
  scenarioLabel: { color: '#64748b', fontSize: 10, fontWeight: '800', letterSpacing: 0.8, marginBottom: 6 },
  scenarioRow: { gap: 6 },
  scenarioChip: {
    backgroundColor: '#111827',
    borderColor: '#334155',
    borderWidth: 1,
    paddingHorizontal: 11,
    paddingVertical: 6,
    borderRadius: 20,
  },
  scenarioChipActive: { backgroundColor: '#1d4ed8', borderColor: '#60a5fa' },
  scenarioChipText: { color: '#94a3b8', fontSize: 11, fontWeight: '700' },
  scenarioChipTextActive: { color: '#eff6ff' },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  controlsRow: { flexDirection: 'row', gap: 10, marginTop: 12 },
  secondaryBtn: {
    flex: 1,
    backgroundColor: '#1e293b',
    paddingVertical: 12,
    borderRadius: 12,
    alignItems: 'center',
    borderWidth: 1,
    borderColor: '#334155',
  },
  secondaryBtnText: { color: '#e2e8f0', fontSize: 13, fontWeight: '700' },
  recordBtn: {
    flex: 1.4,
    backgroundColor: '#059669',
    paddingVertical: 12,
    borderRadius: 12,
    alignItems: 'center',
  },
  recordBtnActive: { backgroundColor: '#dc2626' },
  recordBtnText: { color: '#ffffff', fontSize: 13, fontWeight: '800' },
});
