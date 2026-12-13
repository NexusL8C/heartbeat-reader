import React from 'react';
import { StyleSheet, Text, View } from 'react-native';

interface Props {
  label: string;
  value: string;
  unit?: string;
  subtitle?: string;
  accentColor: string;
  status?: 'normal' | 'warning' | 'critical';
}

export const VitalCard: React.FC<Props> = ({
  label,
  value,
  unit,
  subtitle,
  accentColor,
  status = 'normal',
}) => {
  const borderColor =
    status === 'critical' ? '#ef4444' : status === 'warning' ? '#f59e0b' : '#1f2937';
  const bg =
    status === 'critical' ? '#2a1215' : status === 'warning' ? '#241c0d' : '#111827';

  return (
    <View style={[styles.card, { borderColor, backgroundColor: bg }]}>
      <Text style={styles.label}>{label}</Text>
      <View style={styles.valueRow}>
        <Text style={[styles.value, { color: accentColor }]}>{value}</Text>
        {unit ? <Text style={styles.unit}>{unit}</Text> : null}
      </View>
      {subtitle ? <Text style={styles.sub} numberOfLines={1}>{subtitle}</Text> : null}
    </View>
  );
};

const styles = StyleSheet.create({
  card: {
    flex: 1,
    minWidth: '46%',
    borderRadius: 16,
    padding: 14,
    borderWidth: 1.5,
  },
  label: {
    color: '#94a3b8',
    fontSize: 11,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 0.7,
  },
  valueRow: {
    flexDirection: 'row',
    alignItems: 'baseline',
    gap: 4,
    marginTop: 6,
  },
  value: {
    fontSize: 30,
    fontWeight: '800',
  },
  unit: {
    color: '#94a3b8',
    fontSize: 13,
    fontWeight: '600',
  },
  sub: {
    color: '#64748b',
    fontSize: 11,
    marginTop: 4,
  },
});
