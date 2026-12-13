import React, { useState } from 'react';
import { Alert, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { awsApi } from '../../src/services/awsApi';
import { exportClinicalPdfReport, exportCsvReport } from '../../src/services/reportExport';
import { transportManager } from '../../src/services/transportManager';
import { useHealthStore } from '../../src/store/useHealthStore';

export default function HistoryReportsScreen() {
  const profile = useHealthStore((s) => s.profile);
  const measurements = useHealthStore((s) => s.measurements);
  const sessions = useHealthStore((s) => s.sessions);
  const alerts = useHealthStore((s) => s.alerts);
  const ecgBuffer = useHealthStore((s) => s.ecgBuffer);
  const latestAiAnalysis = useHealthStore((s) => s.latestAiAnalysis);
  const aiHistory = useHealthStore((s) => s.aiHistory);
  const acknowledgeAlert = useHealthStore((s) => s.acknowledgeAlert);

  const [alertFilter, setAlertFilter] = useState<'ALL' | 'CRITICAL' | 'HIGH'>('ALL');
  const [busy, setBusy] = useState(false);

  const filteredAlerts = alerts.filter((a) =>
    alertFilter === 'ALL' ? true : a.severity === alertFilter
  );

  const handleExportPdf = async (sessionIdx?: number) => {
    setBusy(true);
    try {
      const targetSession = sessionIdx !== undefined ? sessions[sessionIdx] : sessions[0] ?? null;
      await exportClinicalPdfReport(
        profile,
        measurements[0] ?? null,
        targetSession,
        alerts,
        ecgBuffer,
        latestAiAnalysis
      );
    } catch (err: any) {
      Alert.alert('Export Error', err?.message || 'Could not generate PDF report.');
    } finally {
      setBusy(false);
    }
  };

  const handleExportCsv = async () => {
    setBusy(true);
    try {
      await exportCsvReport(measurements, sessions);
    } catch (err: any) {
      Alert.alert('Export Error', err?.message || 'Could not export CSV.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <ScrollView style={styles.screen} contentContainerStyle={styles.content}>
      {/* Doctor Export Panel */}
      <View style={styles.card}>
        <Text style={styles.title}>Clinical Export for Doctor</Text>
        <Text style={styles.sub}>
          Generates a summary with patient demographics, allergies, body measurements, vitals statistics, ECG strip, and alert log.
        </Text>
        <View style={styles.exportRow}>
          <Pressable style={styles.pdfBtn} disabled={busy} onPress={() => handleExportPdf()}>
            <Text style={styles.pdfBtnText}>{busy ? 'Generating...' : 'Export PDF Report'}</Text>
          </Pressable>
          <Pressable style={styles.csvBtn} disabled={busy} onPress={handleExportCsv}>
            <Text style={styles.csvBtnText}>Export CSV Data</Text>
          </Pressable>
        </View>
      </View>

      {/* Recorded Monitoring Sessions */}
      <View style={styles.card}>
        <Text style={styles.title}>Recorded Sessions ({sessions.length})</Text>
        {sessions.length === 0 ? (
          <Text style={styles.empty}>
            No sessions recorded yet. Press "Record Session" on the Live Monitor tab to capture ECG + vitals.
          </Text>
        ) : (
          sessions.map((s, idx) => (
            <View key={s.sessionId} style={styles.sessionItem}>
              <View style={{ flex: 1 }}>
                <Text style={styles.sessionHead}>
                  {new Date(s.createdAt).toLocaleString()} ({s.durationSec}s · {s.transportMode})
                </Text>
                <Text style={styles.sessionStats}>
                  HR {s.avgBpm} ({s.minBpm}–{s.maxBpm}) BPM · SpO2 {s.avgSpo2}% · Temp {s.avgTempC ?? '--'}°C
                </Text>
                <Text style={styles.sessionMeta}>
                  ECG samples: {s.ecgSampleCount ?? 0} · Alerts: {s.alertCount}
                </Text>
              </View>
              <Pressable style={styles.smallPdfBtn} onPress={() => handleExportPdf(idx)}>
                <Text style={styles.smallPdfText}>PDF</Text>
              </Pressable>
            </View>
          ))
        )}
      </View>

      {/* AI Assessments History */}
      <View style={styles.card}>
        <Text style={styles.title}>AI Risk & Rhythm Assessments ({aiHistory.length})</Text>
        {aiHistory.length === 0 ? (
          <Text style={styles.empty}>
            No AI analyses yet. Run "Analyze Now" on the Live Monitor tab to record risk & ECG classifications.
          </Text>
        ) : (
          aiHistory.slice(0, 10).map((item) => (
            <View key={item.analyzedAt} style={styles.sessionItem}>
              <View style={{ flex: 1 }}>
                <Text style={styles.sessionHead}>
                  {item.risk.riskLevel} Risk ({item.risk.riskScore}/100) · {item.risk.predictedCondition.replace(/_/g, ' ')}
                </Text>
                <Text style={styles.sessionStats}>
                  ECG: {item.ecg.rhythmClass.replace(/_/g, ' ')} ({Math.round(item.ecg.confidence * 100)}%)
                </Text>
                <Text style={styles.sessionMeta}>
                  {new Date(item.analyzedAt).toLocaleString()} · {item.insight.provider}
                </Text>
              </View>
            </View>
          ))
        )}
      </View>

      {/* Clinical Alert Timeline */}
      <View style={styles.card}>
        <View style={styles.alertHeader}>
          <Text style={styles.title}>Alert Timeline ({filteredAlerts.length})</Text>
          <View style={styles.filterRow}>
            {(['ALL', 'CRITICAL', 'HIGH'] as const).map((f) => (
              <Pressable
                key={f}
                style={[styles.filterPill, alertFilter === f && styles.filterPillActive]}
                onPress={() => setAlertFilter(f)}
              >
                <Text style={[styles.filterText, alertFilter === f && styles.filterTextActive]}>{f}</Text>
              </Pressable>
            ))}
          </View>
        </View>

        {filteredAlerts.length === 0 ? (
          <Text style={styles.empty}>No alerts recorded for this filter.</Text>
        ) : (
          filteredAlerts.map((a, i) => {
            const key = `${a.alertTs || a.timestamp}-${i}`;
            const badgeColor =
              a.severity === 'CRITICAL' ? '#dc2626' : a.severity === 'HIGH' ? '#ea580c' : '#d97706';
            return (
              <View key={key} style={styles.alertItem}>
                <View style={{ flex: 1 }}>
                  <View style={styles.alertTop}>
                    <View style={[styles.sevBadge, { backgroundColor: badgeColor }]}>
                      <Text style={styles.sevText}>{a.severity}</Text>
                    </View>
                    <Text style={styles.alertType}>{a.type}</Text>
                  </View>
                  <Text style={styles.alertMsg}>{a.message}</Text>
                  <Text style={styles.alertTime}>
                    {new Date((a.timestamp || Date.now() / 1000) * 1000).toLocaleString()}
                  </Text>
                </View>
                {!a.acknowledged && a.alertTs ? (
                  <Pressable
                    style={styles.ackBtn}
                    onPress={() => {
                      acknowledgeAlert(a.alertTs!);
                      awsApi.ackAlert(transportManager.getCloudConfig(), a.alertTs!).catch(() => {});
                    }}
                  >
                    <Text style={styles.ackText}>Ack</Text>
                  </Pressable>
                ) : (
                  <Text style={styles.ackedLabel}>Seen</Text>
                )}
              </View>
            );
          })
        )}
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#0b1120' },
  content: { padding: 14, paddingBottom: 36 },
  card: {
    backgroundColor: '#111827',
    borderRadius: 16,
    padding: 15,
    borderWidth: 1,
    borderColor: '#1f2937',
    marginTop: 12,
  },
  title: { color: '#f8fafc', fontSize: 15, fontWeight: '800' },
  sub: { color: '#94a3b8', fontSize: 12, marginTop: 4, lineHeight: 17 },
  exportRow: { flexDirection: 'row', gap: 10, marginTop: 12 },
  pdfBtn: {
    flex: 1.2,
    backgroundColor: '#10b981',
    paddingVertical: 12,
    borderRadius: 12,
    alignItems: 'center',
  },
  pdfBtnText: { color: '#052e16', fontWeight: '800', fontSize: 13 },
  csvBtn: {
    flex: 1,
    backgroundColor: '#1e293b',
    borderColor: '#334155',
    borderWidth: 1,
    paddingVertical: 12,
    borderRadius: 12,
    alignItems: 'center',
  },
  csvBtnText: { color: '#e2e8f0', fontWeight: '700', fontSize: 13 },
  empty: { color: '#64748b', fontSize: 12, marginTop: 10 },
  sessionItem: {
    flexDirection: 'row',
    alignItems: 'center',
    borderTopWidth: 1,
    borderTopColor: '#1f2937',
    paddingVertical: 10,
    marginTop: 6,
  },
  sessionHead: { color: '#f1f5f9', fontSize: 13, fontWeight: '700' },
  sessionStats: { color: '#38bdf8', fontSize: 12, marginTop: 2, fontWeight: '600' },
  sessionMeta: { color: '#64748b', fontSize: 11, marginTop: 2 },
  smallPdfBtn: {
    backgroundColor: '#064e3b',
    borderColor: '#10b981',
    borderWidth: 1,
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: 8,
    marginLeft: 8,
  },
  smallPdfText: { color: '#a7f3d0', fontSize: 11, fontWeight: '800' },
  alertHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 },
  filterRow: { flexDirection: 'row', gap: 4 },
  filterPill: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 8,
    backgroundColor: '#0f172a',
    borderWidth: 1,
    borderColor: '#334155',
  },
  filterPillActive: { backgroundColor: '#1d4ed8', borderColor: '#60a5fa' },
  filterText: { color: '#94a3b8', fontSize: 10, fontWeight: '700' },
  filterTextActive: { color: '#ffffff' },
  alertItem: {
    flexDirection: 'row',
    alignItems: 'center',
    borderTopWidth: 1,
    borderTopColor: '#1f2937',
    paddingVertical: 10,
  },
  alertTop: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  sevBadge: { paddingHorizontal: 6, paddingVertical: 2, borderRadius: 5 },
  sevText: { color: '#ffffff', fontSize: 9, fontWeight: '900' },
  alertType: { color: '#f8fafc', fontSize: 13, fontWeight: '800' },
  alertMsg: { color: '#cbd5e1', fontSize: 12, marginTop: 3 },
  alertTime: { color: '#64748b', fontSize: 10, marginTop: 3 },
  ackBtn: {
    backgroundColor: '#1e293b',
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 8,
    marginLeft: 8,
  },
  ackText: { color: '#38bdf8', fontSize: 11, fontWeight: '700' },
  ackedLabel: { color: '#475569', fontSize: 11, marginLeft: 8 },
});
