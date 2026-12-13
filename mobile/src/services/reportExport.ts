import * as FileSystem from 'expo-file-system';
import * as Print from 'expo-print';
import * as Sharing from 'expo-sharing';
import {
  AiAnalysisResult,
  AlertEvent,
  BodyMeasurement,
  MonitoringSession,
  UserProfile,
} from '../types/health';
import { calculateBodyMetrics } from '../utils/bodyMetrics';

function buildEcgSvgHtml(samplesMv: number[] = []): string {
  const slice = samplesMv.slice(-400);
  if (slice.length < 10) {
    return '<p style="color:#64748b;font-size:12px;">No ECG strip captured for this session.</p>';
  }
  const width = 680;
  const height = 140;
  const midY = height / 2;
  const scaleY = 42;
  const stepX = width / (slice.length - 1);

  const points = slice
    .map((v, idx) => {
      const x = (idx * stepX).toFixed(1);
      const y = Math.max(6, Math.min(height - 6, midY - v * scaleY)).toFixed(1);
      return `${x},${y}`;
    })
    .join(' ');

  return `
    <svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" style="background:#0f172a;border-radius:8px;width:100%;">
      <defs>
        <pattern id="grid" width="20" height="20" patternUnits="userSpaceOnUse">
          <path d="M 20 0 L 0 0 0 20" fill="none" stroke="#1e293b" stroke-width="1"/>
        </pattern>
      </defs>
      <rect width="100%" height="100%" fill="url(#grid)" />
      <polyline fill="none" stroke="#10b981" stroke-width="1.8" points="${points}" />
    </svg>
  `;
}

export async function exportClinicalPdfReport(
  profile: UserProfile,
  latestMeasurement: BodyMeasurement | null,
  session: MonitoringSession | null,
  alerts: AlertEvent[],
  liveEcgSnapshot: number[],
  aiAnalysis?: AiAnalysisResult | null
): Promise<void> {
  const metrics = latestMeasurement ? calculateBodyMetrics(profile, latestMeasurement) : null;
  const ecgData = session?.ecgSamplesMv?.length ? session.ecgSamplesMv : liveEcgSnapshot;
  const recentAlerts = alerts.slice(0, 10);

  const html = `
    <!DOCTYPE html>
    <html>
      <head>
        <meta charset="utf-8" />
        <style>
          body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #0f172a; padding: 24px; }
          h1 { color: #0f766e; margin-bottom: 4px; }
          .sub { color: #64748b; font-size: 12px; margin-bottom: 18px; }
          .section { border: 1px solid #cbd5e1; border-radius: 10px; padding: 14px; margin-bottom: 16px; }
          .section h2 { margin-top: 0; font-size: 15px; color: #0f172a; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px; }
          .grid { display: flex; flex-wrap: wrap; gap: 14px; }
          .metric { flex: 1 1 130px; background: #f8fafc; padding: 10px; border-radius: 8px; }
          .metric .label { font-size: 11px; color: #64748b; text-transform: uppercase; }
          .metric .val { font-size: 18px; font-weight: 700; color: #0f172a; margin-top: 3px; }
          table { width: 100%; border-collapse: collapse; font-size: 12px; }
          th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid #e2e8f0; }
          th { background: #f1f5f9; }
          .crit { color: #dc2626; font-weight: bold; }
          .disclaimer { font-size: 10px; color: #64748b; margin-top: 16px; border-top: 1px solid #e2e8f0; padding-top: 8px; }
        </style>
      </head>
      <body>
        <h1>VitalGuard — Clinical Health Summary</h1>
        <div class="sub">Generated on ${new Date().toLocaleString()} | Multi-Sensor IoT Platform (MAX30100 · AD8232/ADS1115 · MLX90614 · MPU-6500)</div>

        <div class="section">
          <h2>Patient Demographics & Medical Profile</h2>
          <div class="grid">
            <div class="metric"><div class="label">Full Name</div><div class="val">${profile.fullName || 'N/A'}</div></div>
            <div class="metric"><div class="label">DOB / Age</div><div class="val">${profile.dateOfBirth || 'N/A'} (${metrics?.ageYears ?? '--'} yrs)</div></div>
            <div class="metric"><div class="label">Sex / Blood</div><div class="val">${profile.sex} / ${profile.bloodType || '--'}</div></div>
            <div class="metric"><div class="label">Allergies</div><div class="val" style="font-size:13px;">${profile.allergies?.join(', ') || 'None'}</div></div>
          </div>
          <p style="font-size:12px;margin-top:10px;">
            <strong>Conditions:</strong> ${profile.conditions?.join(', ') || 'None'} &nbsp;|&nbsp;
            <strong>Medications:</strong> ${profile.medications?.join(', ') || 'None'}
          </p>
        </div>

        <div class="section">
          <h2>Latest Body Measurements & Derived Metrics</h2>
          ${
            latestMeasurement && metrics
              ? `<div class="grid">
                  <div class="metric"><div class="label">Height / Weight</div><div class="val">${latestMeasurement.heightCm} cm / ${latestMeasurement.weightKg} kg</div></div>
                  <div class="metric"><div class="label">BMI</div><div class="val">${metrics.bmi} (${metrics.bmiCategory})</div></div>
                  <div class="metric"><div class="label">Waist / WHtR</div><div class="val">${latestMeasurement.waistCm ?? '--'} cm (${metrics.whtr ?? '--'})</div></div>
                  <div class="metric"><div class="label">Est. Body Fat</div><div class="val">${metrics.bodyFatPct !== null ? `${metrics.bodyFatPct}%` : '--'}</div></div>
                  <div class="metric"><div class="label">BMR / Max HR</div><div class="val">${metrics.bmrKcal ?? '--'} kcal / ${metrics.estimatedMaxHr ?? '--'}</div></div>
                </div>`
              : '<p style="font-size:12px;color:#64748b;">No body measurements recorded yet.</p>'
          }
        </div>

        ${
          session
            ? `<div class="section">
                <h2>Monitoring Session Summary (${new Date(session.createdAt).toLocaleString()})</h2>
                <div class="grid">
                  <div class="metric"><div class="label">Duration</div><div class="val">${session.durationSec} s</div></div>
                  <div class="metric"><div class="label">Heart Rate (Avg / Min–Max)</div><div class="val">${session.avgBpm} (${session.minBpm}–${session.maxBpm})</div></div>
                  <div class="metric"><div class="label">SpO2 (Avg / Min)</div><div class="val">${session.avgSpo2}% / ${session.minSpo2}%</div></div>
                  <div class="metric"><div class="label">Body Temp (Avg / Max)</div><div class="val">${session.avgTempC ?? '--'}°C / ${session.maxTempC ?? '--'}°C</div></div>
                </div>
              </div>`
            : ''
        }

        <div class="section">
          <h2>Single-Lead ECG Waveform Strip (AD8232 + ADS1115, 0.5–40 Hz + 50 Hz Notch)</h2>
          ${buildEcgSvgHtml(ecgData)}
        </div>

        ${
          aiAnalysis
            ? `<div class="section">
                <h2>AI Early-Risk & ECG Rhythm Decision Support</h2>
                <div class="grid">
                  <div class="metric"><div class="label">Early Risk Score</div><div class="val">${aiAnalysis.risk.riskScore}/100 (${aiAnalysis.risk.riskLevel})</div></div>
                  <div class="metric"><div class="label">Predicted Pattern</div><div class="val" style="font-size:14px;">${aiAnalysis.risk.predictedCondition.replace(/_/g, ' ')}</div></div>
                  <div class="metric"><div class="label">ECG Rhythm Class</div><div class="val" style="font-size:14px;">${aiAnalysis.ecg.rhythmClass.replace(/_/g, ' ')} (${Math.round(aiAnalysis.ecg.confidence * 100)}%)</div></div>
                </div>
                <p style="font-size:12px;margin-top:10px;"><strong>${aiAnalysis.insight.headline}:</strong> ${aiAnalysis.insight.summary}</p>
                <p style="font-size:11px;color:#475569;"><strong>Top Drivers:</strong> ${aiAnalysis.risk.topFactors.join(' · ')}</p>
              </div>`
            : ''
        }

        <div class="section">
          <h2>Recent Clinical Alerts</h2>
          ${
            recentAlerts.length
              ? `<table>
                  <thead><tr><th>Time</th><th>Type</th><th>Severity</th><th>Details</th></tr></thead>
                  <tbody>
                    ${recentAlerts
                      .map(
                        (a) =>
                          `<tr><td>${new Date(a.timestamp * 1000).toLocaleString()}</td><td class="${
                            a.severity === 'CRITICAL' ? 'crit' : ''
                          }">${a.type}</td><td>${a.severity}</td><td>${a.message}</td></tr>`
                      )
                      .join('')}
                  </tbody>
                </table>`
              : '<p style="font-size:12px;color:#64748b;">No alerts triggered.</p>'
          }
        </div>

        <div class="disclaimer">
          Notice: VitalGuard is an academic IoT prototype for educational and personal wellness tracking. It is not a certified medical diagnostic device.
        </div>
      </body>
    </html>
  `;

  const { uri } = await Print.printToFileAsync({ html });
  if (await Sharing.isAvailableAsync()) {
    await Sharing.shareAsync(uri, { mimeType: 'application/pdf', dialogTitle: 'Share Clinical PDF Report' });
  }
}

export async function exportCsvReport(
  measurements: BodyMeasurement[],
  sessions: MonitoringSession[]
): Promise<void> {
  const lines: string[] = [
    '# BODY MEASUREMENTS',
    'measuredAt,heightCm,weightKg,waistCm,chestCm,neckCm,hipCm,restingHr,systolicBp,diastolicBp,notes',
    ...measurements.map((m) =>
      [
        m.measuredAt,
        m.heightCm,
        m.weightKg,
        m.waistCm ?? '',
        m.chestCm ?? '',
        m.neckCm ?? '',
        m.hipCm ?? '',
        m.restingHr ?? '',
        m.systolicBp ?? '',
        m.diastolicBp ?? '',
        `"${(m.notes || '').replace(/"/g, '""')}"`,
      ].join(',')
    ),
    '',
    '# MONITORING SESSIONS',
    'sessionId,createdAt,durationSec,avgBpm,minBpm,maxBpm,avgSpo2,minSpo2,avgTempC,maxTempC,alertCount,transportMode',
    ...sessions.map((s) =>
      [
        s.sessionId,
        s.createdAt,
        s.durationSec,
        s.avgBpm,
        s.minBpm,
        s.maxBpm,
        s.avgSpo2,
        s.minSpo2,
        s.avgTempC ?? '',
        s.maxTempC ?? '',
        s.alertCount,
        s.transportMode,
      ].join(',')
    ),
  ];

  const fileUri = `${FileSystem.documentDirectory}vitalguard_export_${Date.now()}.csv`;
  await FileSystem.writeAsStringAsync(fileUri, lines.join('\n'), {
    encoding: FileSystem.EncodingType.UTF8,
  });
  if (await Sharing.isAvailableAsync()) {
    await Sharing.shareAsync(fileUri, { mimeType: 'text/csv', dialogTitle: 'Export VitalGuard CSV' });
  }
}
