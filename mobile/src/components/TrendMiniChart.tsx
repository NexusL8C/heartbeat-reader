import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Svg, { Circle, Line, Polyline } from 'react-native-svg';

interface Props {
  title: string;
  values: number[];
  color: string;
  unit?: string;
  height?: number;
}

export const TrendMiniChart: React.FC<Props> = ({
  title,
  values,
  color,
  unit = '',
  height = 110,
}) => {
  const width = 320;
  const pad = 12;

  if (values.length < 2) {
    return (
      <View style={styles.box}>
        <Text style={styles.title}>{title}</Text>
        <Text style={styles.empty}>Collecting trend data...</Text>
      </View>
    );
  }

  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(1, max - min);
  const stepX = (width - pad * 2) / (values.length - 1);

  const coords = values.map((v, i) => {
    const x = pad + i * stepX;
    const y = height - pad - ((v - min) / span) * (height - pad * 2);
    return { x, y };
  });

  const points = coords.map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ');
  const latest = values[values.length - 1];

  return (
    <View style={styles.box}>
      <View style={styles.row}>
        <Text style={styles.title}>{title}</Text>
        <Text style={[styles.badge, { color }]}>
          {latest.toFixed(1)}
          {unit} (min {min.toFixed(1)} · max {max.toFixed(1)})
        </Text>
      </View>
      <Svg width="100%" height={height} viewBox={`0 0 ${width} ${height}`}>
        <Line x1={pad} y1={pad} x2={width - pad} y2={pad} stroke="#1f2937" strokeDasharray="3,3" />
        <Line x1={pad} y1={height - pad} x2={width - pad} y2={height - pad} stroke="#1f2937" strokeDasharray="3,3" />
        <Polyline points={points} fill="none" stroke={color} strokeWidth={2.5} strokeLinejoin="round" />
        <Circle
          cx={coords[coords.length - 1].x}
          cy={coords[coords.length - 1].y}
          r={4}
          fill={color}
        />
      </Svg>
    </View>
  );
};

const styles = StyleSheet.create({
  box: {
    backgroundColor: '#111827',
    borderRadius: 16,
    padding: 14,
    borderWidth: 1,
    borderColor: '#1f2937',
    marginTop: 12,
  },
  row: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 },
  title: { color: '#e2e8f0', fontSize: 13, fontWeight: '700' },
  badge: { fontSize: 11, fontWeight: '700' },
  empty: { color: '#64748b', fontSize: 12, paddingVertical: 16, textAlign: 'center' },
});
