import React from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { transportManager } from '../services/transportManager';
import { useHealthStore } from '../store/useHealthStore';

export const AiInsightsCard: React.FC = () => {
  const analysis = useHealthStore((s) => s.latestAiAnalysis);
  const loading = useHealthStore((s) => s.aiLoading);

  const riskColor =
    !analysis
      ? '#38bdf8'
      : analysis.risk.riskLevel === 'HIGH'
      ? '#ef4444'
      : analysis.risk.riskLevel === 'ELEVATED'
      ? '#f97316'
      : analysis.risk.riskLevel === 'MODERATE'
      ? '#fbbf24'
      : '#10b981';

  const rhythmColor =
    !analysis
      ? '#94a3b8'
      : analysis.ecg.rhythmClass === 'NORMAL_SINUS'
      ? '#10b981'
      : analysis.ecg.rhythmClass === 'NOISY_ARTIFACT' || analysis.ecg.rhythmClass === 'LEADS_OFF'
      ? '#fbbf24'
      : '#f87171';

  return (
    <View style={styles.card}>
      <View style={styles.headerRow}>
        <View>
          <Text style={styles.kicker}>3-LAYER CLOUD AI</Text>
          <Text style={styles.title}>Early Risk & ECG Rhythm Analysis</Text>
        </View>
        <Pressable
          style={[styles.runBtn, loading && { opacity: 0.65 }]}
          disabled={loading}
          onPress={() => transportManager.runAiAnalysis()}
        >
          {loading ? (
            <ActivityIndicator size="small" color="#052e16" />
          ) : (
            <Text style={styles.runBtnText}>Analyze Now</Text>
          )}
        </Pressable>
      </View>

      {!analysis ? (
        <Text style={styles.placeholder}>
          Tap "Analyze Now" to evaluate live vital trends, body measurements, past incidents, and the 10-second AD8232 ECG strip using the cloud AI pipeline.
        </Text>
      ) : (
        <>
          {/* Layer 1 + Layer 2 Metrics Row */}
          <View style={styles.pillGrid}>
            <View style={[styles.metricBox, { borderColor: riskColor }]}>
              <Text style={styles.metricLabel}>EARLY RISK SCORE</Text>
              <View style={styles.scoreRow}>
                <Text style={[styles.scoreVal, { color: riskColor }]}>{analysis.risk.riskScore}</Text>
                <Text style={styles.scoreMax}>/100</Text>
                <View style={[styles.levelBadge, { backgroundColor: riskColor }]}>
                  <Text style={styles.levelText}>{analysis.risk.riskLevel}</Text>
                </View>
              </View>
              <View style={styles.barTrack}>
                <View
                  style={[
                    styles.barFill,
                    { width: `${Math.min(100, Math.max(4, analysis.risk.riskScore))}%`, backgroundColor: riskColor },
                  ]}
                />
              </View>
              <Text style={styles.metricSub} numberOfLines={1}>
                {analysis.risk.predictedCondition.replace(/_/g, ' ')}
              </Text>
            </View>

            <View style={[styles.metricBox, { borderColor: rhythmColor }]}>
              <Text style={styles.metricLabel}>ECG RHYTHM CLASS</Text>
              <Text style={[styles.rhythmVal, { color: rhythmColor }]} numberOfLines={1}>
                {analysis.ecg.rhythmClass.replace(/_/g, ' ')}
              </Text>
              <Text style={styles.metricSub}>
                Confidence {Math.round(analysis.ecg.confidence * 100)}% · SQI{' '}
                {Math.round(analysis.ecg.signalQuality * 100)}%
              </Text>
              <Text style={styles.backendTag} numberOfLines={1}>
                {analysis.ecg.modelBackend}
              </Text>
            </View>
          </View>

          {/* Layer 3 Clinical Context Explanation */}
          <View style={styles.insightBox}>
            <Text style={styles.insightHeadline}>{analysis.insight.headline}</Text>
            <Text style={styles.insightSummary}>{analysis.insight.summary}</Text>

            {analysis.risk.topFactors.length > 0 && (
              <View style={styles.factorsWrap}>
                <Text style={styles.subHeading}>Key Contributing Factors</Text>
                {analysis.risk.topFactors.map((f, i) => (
                  <Text key={`f-${i}`} style={styles.bullet}>
                    • {f}
                  </Text>
                ))}
              </View>
            )}

            {analysis.insight.recommendations.length > 0 && (
              <View style={styles.factorsWrap}>
                <Text style={styles.subHeading}>Suggested Actions</Text>
                {analysis.insight.recommendations.map((r, i) => (
                  <Text key={`r-${i}`} style={styles.recBullet}>
                    → {r}
                  </Text>
                ))}
              </View>
            )}
          </View>

          <View style={styles.metaFooter}>
            <Text style={styles.metaText}>
              {new Date(analysis.analyzedAt).toLocaleTimeString()} · {analysis.insight.provider}
            </Text>
            <Text style={styles.disclaimer}>{analysis.disclaimer}</Text>
          </View>
        </>
      )}
    </View>
  );
};

const styles = StyleSheet.create({
  card: {
    backgroundColor: '#111827',
    borderRadius: 16,
    padding: 14,
    borderWidth: 1,
    borderColor: '#1e3a5f',
    marginTop: 12,
  },
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 8,
  },
  kicker: { color: '#38bdf8', fontSize: 10, fontWeight: '800', letterSpacing: 1 },
  title: { color: '#f8fafc', fontSize: 15, fontWeight: '800', marginTop: 2 },
  runBtn: {
    backgroundColor: '#10b981',
    paddingHorizontal: 13,
    paddingVertical: 8,
    borderRadius: 10,
    minWidth: 96,
    alignItems: 'center',
  },
  runBtnText: { color: '#052e16', fontSize: 12, fontWeight: '900' },
  placeholder: { color: '#94a3b8', fontSize: 12, marginTop: 10, lineHeight: 17 },
  pillGrid: { flexDirection: 'row', gap: 10, marginTop: 12 },
  metricBox: {
    flex: 1,
    backgroundColor: '#0f172a',
    borderRadius: 12,
    padding: 10,
    borderWidth: 1,
  },
  metricLabel: { color: '#94a3b8', fontSize: 9, fontWeight: '800', letterSpacing: 0.7 },
  scoreRow: { flexDirection: 'row', alignItems: 'baseline', gap: 4, marginTop: 4 },
  scoreVal: { fontSize: 26, fontWeight: '900' },
  scoreMax: { color: '#64748b', fontSize: 12, fontWeight: '700' },
  levelBadge: { paddingHorizontal: 6, paddingVertical: 2, borderRadius: 6, marginLeft: 'auto' },
  levelText: { color: '#0b1120', fontSize: 9, fontWeight: '900' },
  barTrack: { height: 5, backgroundColor: '#1e293b', borderRadius: 4, marginTop: 6, overflow: 'hidden' },
  barFill: { height: '100%', borderRadius: 4 },
  rhythmVal: { fontSize: 15, fontWeight: '900', marginTop: 6 },
  metricSub: { color: '#cbd5e1', fontSize: 10, marginTop: 5, fontWeight: '600' },
  backendTag: { color: '#64748b', fontSize: 9, marginTop: 3 },
  insightBox: {
    backgroundColor: '#0f172a',
    borderRadius: 12,
    padding: 12,
    marginTop: 10,
    borderWidth: 1,
    borderColor: '#1e293b',
  },
  insightHeadline: { color: '#f8fafc', fontSize: 13, fontWeight: '800' },
  insightSummary: { color: '#cbd5e1', fontSize: 12, marginTop: 5, lineHeight: 17 },
  factorsWrap: { marginTop: 8 },
  subHeading: { color: '#94a3b8', fontSize: 10, fontWeight: '800', textTransform: 'uppercase', marginBottom: 3 },
  bullet: { color: '#cbd5e1', fontSize: 11, lineHeight: 16 },
  recBullet: { color: '#38bdf8', fontSize: 11, lineHeight: 16, fontWeight: '600' },
  metaFooter: { marginTop: 10 },
  metaText: { color: '#64748b', fontSize: 10, fontWeight: '600' },
  disclaimer: { color: '#64748b', fontSize: 10, marginTop: 3, fontStyle: 'italic' },
});
