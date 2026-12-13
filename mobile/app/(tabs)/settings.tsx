import React, { useState } from 'react';
import { Alert, Pressable, ScrollView, StyleSheet, Switch, Text, TextInput, View } from 'react-native';
import { awsApi } from '../../src/services/awsApi';
import { bleService } from '../../src/services/bleService';
import { dialPhoneNumber, sendEmergencySms } from '../../src/services/emergencyService';
import { transportManager } from '../../src/services/transportManager';
import { useHealthStore } from '../../src/store/useHealthStore';
import { BleDeviceInfo, ThresholdConfig } from '../../src/types/health';

const StepperRow: React.FC<{
  label: string;
  value: number;
  unit: string;
  step: number;
  min: number;
  max: number;
  disabled?: boolean;
  onChange: (v: number) => void;
}> = ({ label, value, unit, step, min, max, disabled, onChange }) => (
  <View style={[styles.stepRow, disabled && { opacity: 0.45 }]}>
    <Text style={styles.stepLabel}>{label}</Text>
    <View style={styles.stepControls}>
      <Pressable
        disabled={disabled}
        style={styles.stepBtn}
        onPress={() => onChange(Math.max(min, Math.round((value - step) * 10) / 10))}
      >
        <Text style={styles.stepBtnText}>-</Text>
      </Pressable>
      <Text style={styles.stepVal}>
        {value} {unit}
      </Text>
      <Pressable
        disabled={disabled}
        style={styles.stepBtn}
        onPress={() => onChange(Math.min(max, Math.round((value + step) * 10) / 10))}
      >
        <Text style={styles.stepBtnText}>+</Text>
      </Pressable>
    </View>
  </View>
);

export default function SettingsScreen() {
  const thresholds = useHealthStore((s) => s.thresholds);
  const setThresholds = useHealthStore((s) => s.setThresholds);
  const recalcPersonalizedThresholds = useHealthStore((s) => s.recalcPersonalizedThresholds);
  const profile = useHealthStore((s) => s.profile);
  const setProfile = useHealthStore((s) => s.setProfile);
  const apiUrl = useHealthStore((s) => s.apiUrl);
  const wsUrl = useHealthStore((s) => s.wsUrl);
  const piWsUrl = useHealthStore((s) => s.piWsUrl);
  const setCloudUrls = useHealthStore((s) => s.setCloudUrls);
  const includeGpsInSms = useHealthStore((s) => s.includeGpsInSms);
  const setIncludeGpsInSms = useHealthStore((s) => s.setIncludeGpsInSms);
  const connectedBleName = useHealthStore((s) => s.connectedBleName);
  const authEmail = useHealthStore((s) => s.authEmail);
  const setAuth = useHealthStore((s) => s.setAuth);
  const latest = useHealthStore((s) => s.latestTelemetry);

  // BLE scanner state
  const [scanning, setScanning] = useState(false);
  const [bleDevices, setBleDevices] = useState<BleDeviceInfo[]>([]);

  // Cloud URLs & login
  const [apiInput, setApiInput] = useState(apiUrl);
  const [wsInput, setWsInput] = useState(wsUrl);
  const [piWsInput, setPiWsInput] = useState(piWsUrl);
  const [emailInput, setEmailInput] = useState(authEmail || 'demo@vitalguard.local');
  const [passwordInput, setPasswordInput] = useState('VitalGuard2026');

  // New emergency contact form
  const [contactName, setContactName] = useState('');
  const [contactPhone, setContactPhone] = useState('');

  const handleBleScan = async () => {
    setBleDevices([]);
    setScanning(true);
    try {
      await bleService.scanDevices((dev) => {
        setBleDevices((prev) => (prev.some((d) => d.id === dev.id) ? prev : [...prev, dev]));
      }, 6500);
    } catch (err: any) {
      Alert.alert('Bluetooth Info', err?.message || 'BLE scan failed.');
    } finally {
      setScanning(false);
    }
  };

  const handleConnectBle = async (dev: BleDeviceInfo) => {
    try {
      await transportManager.connectBleDevice(dev.id);
      Alert.alert('Bluetooth Connected', `Streaming live vitals & ECG from ${dev.name}.`);
    } catch (err: any) {
      Alert.alert('BLE Connection Error', err?.message || 'Could not connect.');
    }
  };

  const updateThresholdField = <K extends keyof ThresholdConfig>(key: K, val: ThresholdConfig[K]) => {
    setThresholds({ ...thresholds, [key]: val });
  };

  const handlePushThresholds = async () => {
    const res = await transportManager.pushThresholds(useHealthStore.getState().thresholds);
    const parts = [];
    if (res.bleSynced) parts.push('Raspberry Pi (BLE)');
    if (res.cloudSynced) parts.push('AWS Cloud / IoT Shadow');
    Alert.alert(
      'Thresholds Saved',
      parts.length ? `Synced to: ${parts.join(' & ')}` : 'Saved locally on device.'
    );
  };

  const handleSaveUrlsAndTest = async () => {
    setCloudUrls(apiInput.trim(), wsInput.trim(), piWsInput.trim());
    const ok = await awsApi.checkHealth({
      apiUrl: apiInput.trim(),
      wsUrl: wsInput.trim(),
      userId: useHealthStore.getState().userId,
    });
    if (ok) {
      await transportManager.pullCloudData();
      Alert.alert('Cloud Connected', 'Backend health OK and profile/history synced!');
    } else {
      Alert.alert('Saved URLs', 'Could not reach backend right now. Verify IP/AWS URL when server is running.');
    }
  };

  const handleLogin = async () => {
    try {
      const res = await awsApi.login(transportManager.getCloudConfig(), emailInput.trim(), passwordInput);
      setAuth(res.email, res.token, res.userId);
      await transportManager.pullCloudData();
      Alert.alert('Signed In', `Authenticated as ${res.email}`);
    } catch (err: any) {
      Alert.alert('Sign In Failed', err?.message || 'Check server URL and credentials.');
    }
  };

  const handleAddContact = () => {
    if (!contactName.trim() || !contactPhone.trim()) return;
    setProfile({
      ...profile,
      emergencyContacts: [
        ...profile.emergencyContacts,
        { name: contactName.trim(), phone: contactPhone.trim(), relation: 'Emergency Contact' },
      ],
    });
    setContactName('');
    setContactPhone('');
  };

  return (
    <ScrollView style={styles.screen} contentContainerStyle={styles.content}>
      {/* 1. Bluetooth Low Energy Pairing */}
      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Bluetooth Sensor Pairing (BLE)</Text>
        <Text style={styles.hint}>
          {connectedBleName
            ? `Connected to: ${connectedBleName}`
            : 'Scan for VitalGuard-Pi (requires Expo Development Build for native BLE).'}
        </Text>
        <View style={styles.row}>
          <Pressable style={styles.primaryBtn} onPress={handleBleScan} disabled={scanning}>
            <Text style={styles.primaryBtnText}>{scanning ? 'Scanning...' : 'Scan for Raspberry Pi'}</Text>
          </Pressable>
          {connectedBleName && (
            <Pressable style={styles.dangerBtn} onPress={() => transportManager.disconnectBle()}>
              <Text style={styles.dangerBtnText}>Disconnect</Text>
            </Pressable>
          )}
        </View>
        {bleDevices.map((d) => (
          <Pressable key={d.id} style={styles.bleRow} onPress={() => handleConnectBle(d)}>
            <View>
              <Text style={styles.bleName}>{d.name}</Text>
              <Text style={styles.bleId}>{d.id} · RSSI {d.rssi ?? '--'} dBm</Text>
            </View>
            <Text style={styles.connectLink}>Connect</Text>
          </Pressable>
        ))}
      </View>

      {/* 2. Personalized Alert Thresholds */}
      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Customizable Alert Thresholds</Text>
        <View style={styles.switchRow}>
          <View style={{ flex: 1 }}>
            <Text style={styles.switchTitle}>Auto-personalize from body profile</Text>
            <Text style={styles.hint}>Derives HR & anaphylaxis limits from age, resting HR, and allergies.</Text>
          </View>
          <Switch
            value={thresholds.autoPersonalize}
            onValueChange={(val) => {
              if (val) {
                recalcPersonalizedThresholds();
              } else {
                updateThresholdField('autoPersonalize', false);
              }
            }}
            trackColor={{ true: '#10b981', false: '#334155' }}
          />
        </View>

        <StepperRow label="Min Heart Rate (Bradycardia)" value={thresholds.minBpm} unit="BPM" step={2} min={35} max={75} disabled={thresholds.autoPersonalize} onChange={(v) => updateThresholdField('minBpm', v)} />
        <StepperRow label="Max Heart Rate (Tachycardia)" value={thresholds.maxBpm} unit="BPM" step={5} min={90} max={180} disabled={thresholds.autoPersonalize} onChange={(v) => updateThresholdField('maxBpm', v)} />
        <StepperRow label="Min SpO2 (Hypoxia)" value={thresholds.minSpo2} unit="%" step={1} min={80} max={96} disabled={thresholds.autoPersonalize} onChange={(v) => updateThresholdField('minSpo2', v)} />
        <StepperRow label="Anaphylaxis HR Trigger" value={thresholds.anaphylaxisBpm} unit="BPM" step={5} min={100} max={160} disabled={thresholds.autoPersonalize} onChange={(v) => updateThresholdField('anaphylaxisBpm', v)} />
        <StepperRow label="High Temp (Fever)" value={thresholds.highTempC} unit="°C" step={0.2} min={37.2} max={40.0} onChange={(v) => updateThresholdField('highTempC', v)} />
        <StepperRow label="Low Temp (Hypothermia)" value={thresholds.lowTempC} unit="°C" step={0.2} min={33.0} max={36.0} onChange={(v) => updateThresholdField('lowTempC', v)} />
        <StepperRow label="Fall Impact Threshold" value={thresholds.fallGThreshold} unit="g" step={0.1} min={1.8} max={4.5} onChange={(v) => updateThresholdField('fallGThreshold', v)} />
        <StepperRow label="MLX90614 Skin-to-Core Offset" value={thresholds.tempCalibrationOffsetC} unit="°C" step={0.1} min={-1.0} max={2.5} onChange={(v) => updateThresholdField('tempCalibrationOffsetC', v)} />

        <Pressable style={[styles.primaryBtn, { marginTop: 12 }]} onPress={handlePushThresholds}>
          <Text style={styles.primaryBtnText}>Save & Push Thresholds to Pi / AWS</Text>
        </Pressable>
      </View>

      {/* 3. Emergency Contacts & GPS */}
      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Emergency Contacts & GPS Actions</Text>
        <View style={styles.switchRow}>
          <Text style={styles.switchTitle}>Attach GPS Google Maps link to SOS SMS</Text>
          <Switch value={includeGpsInSms} onValueChange={setIncludeGpsInSms} trackColor={{ true: '#10b981', false: '#334155' }} />
        </View>

        {profile.emergencyContacts.map((c, idx) => (
          <View key={`${c.phone}-${idx}`} style={styles.contactRow}>
            <View style={{ flex: 1 }}>
              <Text style={styles.bleName}>{c.name}</Text>
              <Text style={styles.bleId}>{c.phone} · {c.relation}</Text>
            </View>
            <Pressable style={styles.smallBtn} onPress={() => dialPhoneNumber(c.phone)}>
              <Text style={styles.smallBtnText}>Call</Text>
            </Pressable>
            <Pressable
              style={[styles.smallBtn, { backgroundColor: '#0284c7' }]}
              onPress={() => sendEmergencySms(c, profile.fullName, null, latest, includeGpsInSms)}
            >
              <Text style={styles.smallBtnText}>SMS</Text>
            </Pressable>
          </View>
        ))}

        <View style={styles.row}>
          <TextInput style={[styles.input, { flex: 1 }]} value={contactName} onChangeText={setContactName} placeholder="Contact Name" placeholderTextColor="#475569" />
          <TextInput style={[styles.input, { flex: 1 }]} value={contactPhone} onChangeText={setContactPhone} placeholder="+407..." keyboardType="phone-pad" placeholderTextColor="#475569" />
        </View>
        <Pressable style={[styles.secondaryBtn, { marginTop: 8 }]} onPress={handleAddContact}>
          <Text style={styles.secondaryBtnText}>+ Add Emergency Contact</Text>
        </Pressable>
      </View>

      {/* 4. AWS Cloud / Local Dev Server Config & Account */}
      <View style={styles.card}>
        <Text style={styles.sectionTitle}>AWS Cloud & Local Server Endpoints</Text>
        <Text style={styles.fieldLabel}>AWS / Local REST API URL</Text>
        <TextInput style={styles.input} value={apiInput} onChangeText={setApiInput} autoCapitalize="none" />
        <Text style={styles.fieldLabel}>AWS / Local WebSocket Stream URL</Text>
        <TextInput style={styles.input} value={wsInput} onChangeText={setWsInput} autoCapitalize="none" />
        <Text style={styles.fieldLabel}>Direct Raspberry Pi WebSocket URL (Local Wi-Fi)</Text>
        <TextInput style={styles.input} value={piWsInput} onChangeText={setPiWsInput} autoCapitalize="none" />

        <Pressable style={[styles.primaryBtn, { marginTop: 10 }]} onPress={handleSaveUrlsAndTest}>
          <Text style={styles.primaryBtnText}>Save URLs & Sync Cloud</Text>
        </Pressable>

        <Text style={[styles.sectionTitle, { marginTop: 18 }]}>Cloud Account ({authEmail || 'Guest'})</Text>
        <TextInput style={styles.input} value={emailInput} onChangeText={setEmailInput} autoCapitalize="none" placeholder="Email" placeholderTextColor="#475569" />
        <TextInput style={[styles.input, { marginTop: 8 }]} value={passwordInput} onChangeText={setPasswordInput} secureTextEntry placeholder="Password" placeholderTextColor="#475569" />
        <Pressable style={[styles.secondaryBtn, { marginTop: 10 }]} onPress={handleLogin}>
          <Text style={styles.secondaryBtnText}>Sign In to Cloud</Text>
        </Pressable>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#0b1120' },
  content: { padding: 14, paddingBottom: 38 },
  card: {
    backgroundColor: '#111827',
    borderRadius: 16,
    padding: 15,
    borderWidth: 1,
    borderColor: '#1f2937',
    marginTop: 12,
  },
  sectionTitle: { color: '#f8fafc', fontSize: 15, fontWeight: '800', marginBottom: 6 },
  hint: { color: '#94a3b8', fontSize: 12, marginBottom: 8 },
  row: { flexDirection: 'row', gap: 8, marginTop: 6 },
  primaryBtn: {
    flex: 1,
    backgroundColor: '#10b981',
    paddingVertical: 11,
    borderRadius: 12,
    alignItems: 'center',
  },
  primaryBtnText: { color: '#052e16', fontSize: 13, fontWeight: '800' },
  secondaryBtn: {
    backgroundColor: '#1e293b',
    borderColor: '#334155',
    borderWidth: 1,
    paddingVertical: 11,
    borderRadius: 12,
    alignItems: 'center',
  },
  secondaryBtnText: { color: '#e2e8f0', fontSize: 13, fontWeight: '700' },
  dangerBtn: {
    backgroundColor: '#7f1d1d',
    paddingHorizontal: 14,
    paddingVertical: 11,
    borderRadius: 12,
    justifyContent: 'center',
  },
  dangerBtnText: { color: '#fecaca', fontWeight: '800', fontSize: 12 },
  bleRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    borderTopWidth: 1,
    borderTopColor: '#1f2937',
    paddingVertical: 10,
    marginTop: 8,
  },
  bleName: { color: '#f1f5f9', fontSize: 13, fontWeight: '700' },
  bleId: { color: '#64748b', fontSize: 11, marginTop: 2 },
  connectLink: { color: '#10b981', fontWeight: '800', fontSize: 13 },
  switchRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 8,
    gap: 10,
  },
  switchTitle: { color: '#e2e8f0', fontSize: 13, fontWeight: '700' },
  stepRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    borderTopWidth: 1,
    borderTopColor: '#1f2937',
    paddingVertical: 9,
  },
  stepLabel: { color: '#cbd5e1', fontSize: 12, fontWeight: '600', flex: 1 },
  stepControls: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  stepBtn: {
    width: 30,
    height: 30,
    borderRadius: 8,
    backgroundColor: '#1e293b',
    alignItems: 'center',
    justifyContent: 'center',
  },
  stepBtnText: { color: '#f8fafc', fontSize: 16, fontWeight: '800' },
  stepVal: { color: '#38bdf8', fontSize: 13, fontWeight: '800', minWidth: 64, textAlign: 'center' },
  contactRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    borderTopWidth: 1,
    borderTopColor: '#1f2937',
    paddingVertical: 9,
  },
  smallBtn: {
    backgroundColor: '#059669',
    paddingHorizontal: 11,
    paddingVertical: 7,
    borderRadius: 8,
  },
  smallBtnText: { color: '#ffffff', fontSize: 11, fontWeight: '800' },
  fieldLabel: { color: '#94a3b8', fontSize: 11, fontWeight: '600', marginTop: 8, marginBottom: 4 },
  input: {
    backgroundColor: '#0f172a',
    borderWidth: 1,
    borderColor: '#334155',
    borderRadius: 10,
    paddingHorizontal: 11,
    paddingVertical: 9,
    color: '#f8fafc',
    fontSize: 13,
  },
});
