import React, { useMemo } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Svg, { Line, Polyline, Rect } from 'react-native-svg';

interface Props {
  samplesMv: number[];
  leadsOff: boolean;
  bpmEcg: number;
  hrvRmssd: number;
  paused: boolean;
  height?: number;
}

export const EcgWaveformChart: React.FC<Props> = ({
  samplesMv,
  leadsOff,
  bpmEcg,
  hrvRmssd,
  paused,
  height = 170,
}) => {
  const width = 340;

  const polylinePoints = useMemo(() => {
    if (!samplesMv.length) return '';
    // Downsample slightly for ultra-smooth 60fps SVG rendering on mobile
    const stride = samplesMv.length > 320 ? 2 : 1;
    const pts: string[] = [];
    const total = Math.ceil(samplesMv.length / stride);
    const stepX = width / Math.max(1, total - 1);
    const midY = height * 0.56;
    const scaleY = height * 0.34; // ~1.0 mV R-peak stays inside strip comfortably

    let outIdx = 0;
    for (let i = 0; i < samplesMv.length; i += stride) {
      const x = (outIdx * stepX).toFixed(1);
      const y = Math.max(8, Math.min(height - 8, midY - samplesMv[i] * scaleY)).toFixed(1);
      pts.push(`${x},${y}`);
      outIdx++;
    }
    return pts.join(' ');
  }, [samplesMv, height]);

  const verticalLines = Array.from({ length: 17 }, (_, i) => i * 20);
  const horizontalLines = Array.from({ length: 9 }, (_, i) => i * 20);

  return (
    <View style={styles.container}>
      <View style={styles.headerRow}>
        <View style={styles.titleWrap}>
          <View style={[styles.dot, { backgroundColor: leadsOff ? '#f59e0b' : '#10b981' }]} />
          <Text style={styles.title}>LIVE ECG · AD8232 + ADS1115</Text>
        </View>
        <Text style={styles.meta}>
          {paused ? 'PAUSED' : leadsOff ? 'LEADS OFF' : `250 Hz · 50Hz Notch`}
        </Text>
      </View>

      <View style={styles.chartWrap}>
        <Svg width="100%" height={height} viewBox={`0 0 ${width} ${height}`}>
          <Rect x="0" y="0" width={width} height={height} fill="#07111a" rx={10} />
          {verticalLines.map((x) => (
            <Line
              key={`v-${x}`}
              x1={x}
              y1={0}
              x2={x}
              y2={height}
              stroke={x % 100 === 0 ? '#1e3a4c' : '#102230'}
              strokeWidth={x % 100 === 0 ? 1 : 0.6}
            />
          ))}
          {horizontalLines.map((y) => (
            <Line
              key={`h-${y}`}
              x1={0}
              y1={y}
              x2={width}
              y2={y}
              stroke={y % 80 === 0 ? '#1e3a4c' : '#102230'}
              strokeWidth={y % 80 === 0 ? 1 : 0.6}
            />
          ))}
          {!leadsOff && polylinePoints.length > 0 && (
            <Polyline
              points={polylinePoints}
              fill="none"
              stroke="#10b981"
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
            />
          )}
        </Svg>

        {leadsOff && (
          <View style={styles.leadsOffOverlay}>
            <Text style={styles.leadsOffTitle}>ELECTRODES DISCONNECTED</Text>
            <Text style={styles.leadsOffSub}>Check RA / LA / RL adhesive pads (LO+/LO- active)</Text>
          </View>
        )}
      </View>

      <View style={styles.footerRow}>
        <Text style={styles.footerText}>ECG HR: {leadsOff ? '--' : `${bpmEcg || '--'} BPM`}</Text>
        <Text style={styles.footerText}>HRV (RMSSD): {leadsOff ? '--' : `${hrvRmssd || '--'} ms`}</Text>
        <Text style={styles.footerText}>Scale: 10 mm/mV</Text>
      </View>
    </View>
  );
};

const styles = StyleSheet.create({
  container: {
    backgroundColor: '#111827',
    borderRadius: 16,
    padding: 14,
    borderWidth: 1,
    borderColor: '#1f2937',
    marginTop: 12,
  },
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: 8,
  },
  titleWrap: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  dot: { width: 8, height: 8, borderRadius: 4 },
  title: { color: '#e2e8f0', fontSize: 12, fontWeight: '700', letterSpacing: 0.6 },
  meta: { color: '#64748b', fontSize: 11, fontWeight: '600' },
  chartWrap: { position: 'relative', borderRadius: 10, overflow: 'hidden' },
  leadsOffOverlay: {
    ...StyleSheet.absoluteFillObject,
    backgroundColor: 'rgba(15, 23, 42, 0.78)',
    justifyContent: 'center',
    alignItems: 'center',
    padding: 12,
  },
  leadsOffTitle: { color: '#fbbf24', fontSize: 14, fontWeight: '800', letterSpacing: 0.8 },
  leadsOffSub: { color: '#cbd5e1', fontSize: 12, marginTop: 4, textAlign: 'center' },
  footerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginTop: 8,
  },
  footerText: { color: '#94a3b8', fontSize: 11, fontWeight: '600' },
});
