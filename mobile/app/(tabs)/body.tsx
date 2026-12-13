import React, { useMemo, useState } from 'react';
import { Alert, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { TrendMiniChart } from '../../src/components/TrendMiniChart';
import { awsApi } from '../../src/services/awsApi';
import { transportManager } from '../../src/services/transportManager';
import { useHealthStore } from '../../src/store/useHealthStore';
import { BiologicalSex, BodyMeasurement } from '../../src/types/health';
import { calculateBodyMetrics } from '../../src/utils/bodyMetrics';

export default function BodyMeasurementsScreen() {
  const profile = useHealthStore((s) => s.profile);
  const setProfile = useHealthStore((s) => s.setProfile);
  const measurements = useHealthStore((s) => s.measurements);
  const addMeasurement = useHealthStore((s) => s.addMeasurement);
  const deleteMeasurement = useHealthStore((s) => s.deleteMeasurement);

  const latest = measurements[0] ?? null;
  const derived = useMemo(
    () => (latest ? calculateBodyMetrics(profile, latest) : null),
    [profile, latest]
  );

  // Body measurement input state (pre-filled with latest height for convenience)
  const [heightCm, setHeightCm] = useState(latest ? String(latest.heightCm) : '178');
  const [weightKg, setWeightKg] = useState(latest ? String(latest.weightKg) : '75');
  const [waistCm, setWaistCm] = useState(latest?.waistCm ? String(latest.waistCm) : '');
  const [chestCm, setChestCm] = useState(latest?.chestCm ? String(latest.chestCm) : '');
  const [neckCm, setNeckCm] = useState(latest?.neckCm ? String(latest.neckCm) : '');
  const [hipCm, setHipCm] = useState(latest?.hipCm ? String(latest.hipCm) : '');
  const [restingHr, setRestingHr] = useState(latest?.restingHr ? String(latest.restingHr) : '');
  const [systolicBp, setSystolicBp] = useState('');
  const [diastolicBp, setDiastolicBp] = useState('');
  const [notes, setNotes] = useState('');

  // Editable medical profile fields
  const [fullName, setFullName] = useState(profile.fullName);
  const [dob, setDob] = useState(profile.dateOfBirth);
  const [sex, setSex] = useState<BiologicalSex>(profile.sex);
  const [bloodType, setBloodType] = useState(profile.bloodType);
  const [allergiesText, setAllergiesText] = useState(profile.allergies.join(', '));
  const [conditionsText, setConditionsText] = useState(profile.conditions.join(', '));
  const [medsText, setMedsText] = useState(profile.medications.join(', '));

  const parseOpt = (val: string): number | undefined => {
    const n = parseFloat(val.replace(',', '.'));
    return Number.isFinite(n) && n > 0 ? n : undefined;
  };

  const handleAddMeasurement = async () => {
    const h = parseOpt(heightCm);
    const w = parseOpt(weightKg);
    if (!h || !w || h < 50 || h > 260 || w < 15 || w > 350) {
      Alert.alert('Invalid Values', 'Please enter a valid Height (cm) and Weight (kg).');
      return;
    }

    const entry: BodyMeasurement = {
      measuredAt: new Date().toISOString(),
      heightCm: h,
      weightKg: w,
      waistCm: parseOpt(waistCm),
      chestCm: parseOpt(chestCm),
      neckCm: parseOpt(neckCm),
      hipCm: parseOpt(hipCm),
      restingHr: parseOpt(restingHr),
      systolicBp: parseOpt(systolicBp),
      diastolicBp: parseOpt(diastolicBp),
      notes: notes.trim() || undefined,
    };

    addMeasurement(entry);
    setNotes('');
    try {
      await awsApi.addMeasurement(transportManager.getCloudConfig(), entry);
      if (useHealthStore.getState().thresholds.autoPersonalize) {
        await transportManager.pushThresholds(useHealthStore.getState().thresholds);
      }
      Alert.alert('Measurement Logged', 'Saved locally, synced to cloud, and personalized thresholds updated.');
    } catch {
      Alert.alert('Measurement Logged Locally', 'Saved on device. Will sync when connected to cloud.');
    }
  };

  const handleSaveProfile = async () => {
    const splitList = (txt: string) =>
      txt
        .split(',')
        .map((x) => x.trim())
        .filter(Boolean);

    const updated = {
      ...profile,
      fullName: fullName.trim() || 'User',
      dateOfBirth: dob.trim(),
      sex,
      bloodType: bloodType.trim().toUpperCase(),
      allergies: splitList(allergiesText),
      conditions: splitList(conditionsText),
      medications: splitList(medsText),
    };
    setProfile(updated);
    try {
      await awsApi.saveProfile(transportManager.getCloudConfig(), updated);
      await transportManager.pushThresholds(useHealthStore.getState().thresholds);
      Alert.alert('Profile Saved', 'Medical profile synced to AWS cloud & device thresholds updated.');
    } catch {
      Alert.alert('Profile Saved Locally', 'Medical profile stored on device.');
    }
  };

  const weightTrend = useMemo(
    () => [...measurements].reverse().map((m) => m.weightKg),
    [measurements]
  );

  return (
    <ScrollView style={styles.screen} contentContainerStyle={styles.content}>
      {/* Auto-Computed Clinical Health Metrics */}
      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Computed Health Metrics</Text>
        {derived && latest ? (
          <View style={styles.metricsGrid}>
            <View style={styles.metricTile}>
              <Text style={styles.metricLabel}>BMI</Text>
              <Text style={styles.metricVal}>{derived.bmi}</Text>
              <Text style={styles.metricSub}>{derived.bmiCategory}</Text>
            </View>
            <View style={styles.metricTile}>
              <Text style={styles.metricLabel}>Waist / Height</Text>
              <Text style={styles.metricVal}>{derived.whtr ?? '--'}</Text>
              <Text style={styles.metricSub}>{derived.whtrRisk ?? 'Add waist cm'}</Text>
            </View>
            <View style={styles.metricTile}>
              <Text style={styles.metricLabel}>Est. Body Fat</Text>
              <Text style={styles.metricVal}>
                {derived.bodyFatPct !== null ? `${derived.bodyFatPct}%` : '--'}
              </Text>
              <Text style={styles.metricSub}>US Navy method</Text>
            </View>
            <View style={styles.metricTile}>
              <Text style={styles.metricLabel}>BMR</Text>
              <Text style={styles.metricVal}>{derived.bmrKcal ?? '--'}</Text>
              <Text style={styles.metricSub}>kcal / day</Text>
            </View>
            <View style={styles.metricTile}>
              <Text style={styles.metricLabel}>Max HR (220-Age)</Text>
              <Text style={styles.metricVal}>{derived.estimatedMaxHr ?? '--'}</Text>
              <Text style={styles.metricSub}>
                Age {derived.ageYears ?? '--'} · Tanaka {derived.tanakaMaxHr ?? '--'}
              </Text>
            </View>
          </View>
        ) : (
          <Text style={styles.empty}>Log your height and weight below to compute BMI, BMR, Body Fat %, and HR zones.</Text>
        )}
      </View>

      {/* Weight Trend */}
      {weightTrend.length >= 2 && (
        <TrendMiniChart title="Weight Trend (kg)" values={weightTrend} color="#38bdf8" unit=" kg" />
      )}

      {/* Input New Body Measurement */}
      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Log Body Measurements</Text>
        <View style={styles.inputRow}>
          <View style={styles.inputCol}>
            <Text style={styles.fieldLabel}>Height (cm) *</Text>
            <TextInput style={styles.input} keyboardType="decimal-pad" value={heightCm} onChangeText={setHeightCm} placeholder="178" placeholderTextColor="#475569" />
          </View>
          <View style={styles.inputCol}>
            <Text style={styles.fieldLabel}>Weight (kg) *</Text>
            <TextInput style={styles.input} keyboardType="decimal-pad" value={weightKg} onChangeText={setWeightKg} placeholder="75.0" placeholderTextColor="#475569" />
          </View>
        </View>

        <View style={styles.inputRow}>
          <View style={styles.inputCol}>
            <Text style={styles.fieldLabel}>Waist (cm)</Text>
            <TextInput style={styles.input} keyboardType="decimal-pad" value={waistCm} onChangeText={setWaistCm} placeholder="81" placeholderTextColor="#475569" />
          </View>
          <View style={styles.inputCol}>
            <Text style={styles.fieldLabel}>Neck (cm)</Text>
            <TextInput style={styles.input} keyboardType="decimal-pad" value={neckCm} onChangeText={setNeckCm} placeholder="38" placeholderTextColor="#475569" />
          </View>
          <View style={styles.inputCol}>
            <Text style={styles.fieldLabel}>Chest (cm)</Text>
            <TextInput style={styles.input} keyboardType="decimal-pad" value={chestCm} onChangeText={setChestCm} placeholder="98" placeholderTextColor="#475569" />
          </View>
        </View>

        <View style={styles.inputRow}>
          <View style={styles.inputCol}>
            <Text style={styles.fieldLabel}>Hip (cm)</Text>
            <TextInput style={styles.input} keyboardType="decimal-pad" value={hipCm} onChangeText={setHipCm} placeholder="96" placeholderTextColor="#475569" />
          </View>
          <View style={styles.inputCol}>
            <Text style={styles.fieldLabel}>Resting HR</Text>
            <TextInput style={styles.input} keyboardType="number-pad" value={restingHr} onChangeText={setRestingHr} placeholder="66" placeholderTextColor="#475569" />
          </View>
        </View>

        <View style={styles.inputRow}>
          <View style={styles.inputCol}>
            <Text style={styles.fieldLabel}>Systolic BP (mmHg)</Text>
            <TextInput style={styles.input} keyboardType="number-pad" value={systolicBp} onChangeText={setSystolicBp} placeholder="120" placeholderTextColor="#475569" />
          </View>
          <View style={styles.inputCol}>
            <Text style={styles.fieldLabel}>Diastolic BP (mmHg)</Text>
            <TextInput style={styles.input} keyboardType="number-pad" value={diastolicBp} onChangeText={setDiastolicBp} placeholder="80" placeholderTextColor="#475569" />
          </View>
        </View>

        <Text style={styles.fieldLabel}>Notes</Text>
        <TextInput style={styles.input} value={notes} onChangeText={setNotes} placeholder="e.g., Morning check-in before breakfast" placeholderTextColor="#475569" />

        <Pressable style={styles.primaryBtn} onPress={handleAddMeasurement}>
          <Text style={styles.primaryBtnText}>Save Body Measurement</Text>
        </Pressable>
      </View>

      {/* Medical Profile */}
      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Patient & Medical Profile</Text>
        <Text style={styles.fieldLabel}>Full Name</Text>
        <TextInput style={styles.input} value={fullName} onChangeText={setFullName} />

        <View style={styles.inputRow}>
          <View style={styles.inputCol}>
            <Text style={styles.fieldLabel}>Date of Birth (YYYY-MM-DD)</Text>
            <TextInput style={styles.input} value={dob} onChangeText={setDob} placeholder="2002-05-14" placeholderTextColor="#475569" />
          </View>
          <View style={styles.inputCol}>
            <Text style={styles.fieldLabel}>Blood Type</Text>
            <TextInput style={styles.input} value={bloodType} onChangeText={setBloodType} placeholder="O+" placeholderTextColor="#475569" />
          </View>
        </View>

        <Text style={styles.fieldLabel}>Biological Sex (used for BMR & Body Fat %)</Text>
        <View style={styles.sexRow}>
          {(['male', 'female'] as BiologicalSex[]).map((option) => (
            <Pressable
              key={option}
              style={[styles.sexBtn, sex === option && styles.sexBtnActive]}
              onPress={() => setSex(option)}
            >
              <Text style={[styles.sexBtnText, sex === option && styles.sexBtnTextActive]}>
                {option === 'male' ? 'Male' : 'Female'}
              </Text>
            </Pressable>
          ))}
        </View>

        <Text style={styles.fieldLabel}>Allergies (comma separated — personalizes anaphylaxis sensitivity)</Text>
        <TextInput style={styles.input} value={allergiesText} onChangeText={setAllergiesText} placeholder="Peanuts, Bee venom" placeholderTextColor="#475569" />

        <Text style={styles.fieldLabel}>Medical Conditions</Text>
        <TextInput style={styles.input} value={conditionsText} onChangeText={setConditionsText} placeholder="Asthma, Hypertension" placeholderTextColor="#475569" />

        <Text style={styles.fieldLabel}>Medications</Text>
        <TextInput style={styles.input} value={medsText} onChangeText={setMedsText} placeholder="EpiPen 0.3mg" placeholderTextColor="#475569" />

        <Pressable style={styles.primaryBtn} onPress={handleSaveProfile}>
          <Text style={styles.primaryBtnText}>Update Medical Profile</Text>
        </Pressable>
      </View>

      {/* Measurement History */}
      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Measurement Log ({measurements.length})</Text>
        {measurements.map((m) => (
          <View key={m.measuredAt} style={styles.logItem}>
            <View style={{ flex: 1 }}>
              <Text style={styles.logDate}>{new Date(m.measuredAt).toLocaleDateString()} · {m.weightKg} kg · {m.heightCm} cm</Text>
              <Text style={styles.logSub}>
                Waist {m.waistCm ?? '--'} cm · Chest {m.chestCm ?? '--'} cm · Neck {m.neckCm ?? '--'} cm
                {m.restingHr ? ` · RHR ${m.restingHr}` : ''}
              </Text>
            </View>
            <Pressable
              onPress={async () => {
                deleteMeasurement(m.measuredAt);
                awsApi.deleteMeasurement(transportManager.getCloudConfig(), m.measuredAt).catch(() => {});
              }}
            >
              <Text style={styles.deleteText}>Delete</Text>
            </Pressable>
          </View>
        ))}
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
  sectionTitle: { color: '#f8fafc', fontSize: 15, fontWeight: '800', marginBottom: 10 },
  metricsGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  metricTile: {
    flex: 1,
    minWidth: '45%',
    backgroundColor: '#0f172a',
    borderRadius: 12,
    padding: 10,
    borderWidth: 1,
    borderColor: '#1e293b',
  },
  metricLabel: { color: '#94a3b8', fontSize: 10, fontWeight: '700', textTransform: 'uppercase' },
  metricVal: { color: '#10b981', fontSize: 22, fontWeight: '800', marginTop: 2 },
  metricSub: { color: '#64748b', fontSize: 11, marginTop: 2 },
  inputRow: { flexDirection: 'row', gap: 8 },
  inputCol: { flex: 1 },
  fieldLabel: { color: '#94a3b8', fontSize: 11, fontWeight: '600', marginTop: 8, marginBottom: 4 },
  input: {
    backgroundColor: '#0f172a',
    borderWidth: 1,
    borderColor: '#334155',
    borderRadius: 10,
    paddingHorizontal: 11,
    paddingVertical: 9,
    color: '#f8fafc',
    fontSize: 14,
  },
  sexRow: { flexDirection: 'row', gap: 10, marginTop: 4 },
  sexBtn: {
    flex: 1,
    paddingVertical: 10,
    borderRadius: 10,
    backgroundColor: '#0f172a',
    borderWidth: 1,
    borderColor: '#334155',
    alignItems: 'center',
  },
  sexBtnActive: { backgroundColor: '#064e3b', borderColor: '#10b981' },
  sexBtnText: { color: '#94a3b8', fontWeight: '700' },
  sexBtnTextActive: { color: '#ecfdf5' },
  primaryBtn: {
    backgroundColor: '#10b981',
    paddingVertical: 12,
    borderRadius: 12,
    alignItems: 'center',
    marginTop: 14,
  },
  primaryBtnText: { color: '#052e16', fontSize: 14, fontWeight: '800' },
  logItem: {
    flexDirection: 'row',
    alignItems: 'center',
    borderTopWidth: 1,
    borderTopColor: '#1f2937',
    paddingVertical: 10,
  },
  logDate: { color: '#e2e8f0', fontSize: 13, fontWeight: '700' },
  logSub: { color: '#64748b', fontSize: 11, marginTop: 2 },
  deleteText: { color: '#f87171', fontSize: 12, fontWeight: '700', paddingLeft: 10 },
  empty: { color: '#64748b', fontSize: 12 },
});
