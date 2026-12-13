import React, { useEffect, useState } from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import {
  dialPhoneNumber,
  sendEmergencySms,
  stopEmergencyVibration,
  triggerEmergencyVibration,
} from '../services/emergencyService';
import { useHealthStore } from '../store/useHealthStore';

export const FallCountdownModal: React.FC = () => {
  const activeAlert = useHealthStore((s) => s.activeEmergencyAlert);
  const dismiss = useHealthStore((s) => s.dismissEmergencyModal);
  const profile = useHealthStore((s) => s.profile);
  const latest = useHealthStore((s) => s.latestTelemetry);
  const includeGps = useHealthStore((s) => s.includeGpsInSms);

  const [secondsLeft, setSecondsLeft] = useState(20);
  const [smsSent, setSmsSent] = useState(false);

  const primaryContact =
    profile.emergencyContacts.find((c) => c.phone !== '112') ||
    profile.emergencyContacts[0] || { name: 'Emergency Services', phone: '112', relation: 'Emergency' };

  useEffect(() => {
    if (!activeAlert) {
      stopEmergencyVibration();
      return;
    }

    setSecondsLeft(20);
    setSmsSent(false);
    triggerEmergencyVibration();

    const timer = setInterval(() => {
      setSecondsLeft((prev) => {
        if (prev <= 1) {
          clearInterval(timer);
          // Auto-open pre-populated GPS emergency SMS when countdown hits 0
          setSmsSent(true);
          sendEmergencySms(primaryContact, profile.fullName, activeAlert, latest, includeGps).catch(() => {});
          return 0;
        }
        return prev - 1;
      });
    }, 1000);

    return () => {
      clearInterval(timer);
      stopEmergencyVibration();
    };
  }, [activeAlert]);

  if (!activeAlert) return null;

  const isAnaphylaxis = activeAlert.type === 'ANAPHYLAXIS';

  return (
    <Modal visible transparent animationType="fade" statusBarTranslucent>
      <View style={styles.backdrop}>
        <View style={styles.card}>
          <Text style={styles.badge}>
            {isAnaphylaxis ? 'CRITICAL MEDICAL ALERT' : 'EMERGENCY DETECTED'}
          </Text>
          <Text style={styles.title}>{activeAlert.type.replace(/_/g, ' ')}</Text>
          <Text style={styles.message}>{activeAlert.message}</Text>

          {latest && (
            <View style={styles.vitalsPill}>
              <Text style={styles.vitalsText}>
                HR {latest.bpm} BPM · SpO2 {latest.spo2}% · Temp {latest.tempBodyC ?? '--'}°C
              </Text>
            </View>
          )}

          <View style={styles.countdownCircle}>
            <Text style={styles.countdownNum}>{secondsLeft}s</Text>
            <Text style={styles.countdownSub}>
              {smsSent ? 'Emergency SMS opened' : `Auto-alerting ${primaryContact.name}`}
            </Text>
          </View>

          <Pressable
            style={styles.cancelBtn}
            onPress={() => {
              stopEmergencyVibration();
              dismiss();
            }}
          >
            <Text style={styles.cancelText}>I'M OK — CANCEL ALERT</Text>
          </Pressable>

          <View style={styles.actionRow}>
            <Pressable style={styles.call112Btn} onPress={() => dialPhoneNumber('112')}>
              <Text style={styles.actionText}>CALL 112</Text>
            </Pressable>
            <Pressable
              style={styles.smsBtn}
              onPress={() =>
                sendEmergencySms(primaryContact, profile.fullName, activeAlert, latest, includeGps)
              }
            >
              <Text style={styles.actionText}>SEND GPS SMS</Text>
            </Pressable>
          </View>

          {primaryContact.phone !== '112' && (
            <Pressable style={styles.contactBtn} onPress={() => dialPhoneNumber(primaryContact.phone)}>
              <Text style={styles.contactText}>
                Call {primaryContact.name} ({primaryContact.phone})
              </Text>
            </Pressable>
          )}
        </View>
      </View>
    </Modal>
  );
};

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    backgroundColor: 'rgba(127, 29, 29, 0.92)',
    justifyContent: 'center',
    padding: 20,
  },
  card: {
    backgroundColor: '#111827',
    borderRadius: 22,
    padding: 22,
    borderWidth: 2,
    borderColor: '#ef4444',
    alignItems: 'center',
  },
  badge: {
    color: '#fecaca',
    backgroundColor: '#991b1b',
    paddingHorizontal: 12,
    paddingVertical: 4,
    borderRadius: 20,
    fontSize: 11,
    fontWeight: '800',
    letterSpacing: 1,
  },
  title: { color: '#ffffff', fontSize: 24, fontWeight: '900', marginTop: 12, textAlign: 'center' },
  message: { color: '#cbd5e1', fontSize: 14, textAlign: 'center', marginTop: 6 },
  vitalsPill: {
    backgroundColor: '#1f2937',
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: 10,
    marginTop: 14,
  },
  vitalsText: { color: '#38bdf8', fontSize: 13, fontWeight: '700' },
  countdownCircle: {
    marginVertical: 20,
    alignItems: 'center',
  },
  countdownNum: { color: '#ef4444', fontSize: 54, fontWeight: '900' },
  countdownSub: { color: '#94a3b8', fontSize: 12, marginTop: 2 },
  cancelBtn: {
    width: '100%',
    backgroundColor: '#10b981',
    paddingVertical: 15,
    borderRadius: 14,
    alignItems: 'center',
  },
  cancelText: { color: '#052e16', fontSize: 16, fontWeight: '900' },
  actionRow: {
    flexDirection: 'row',
    gap: 10,
    width: '100%',
    marginTop: 12,
  },
  call112Btn: {
    flex: 1,
    backgroundColor: '#dc2626',
    paddingVertical: 13,
    borderRadius: 12,
    alignItems: 'center',
  },
  smsBtn: {
    flex: 1,
    backgroundColor: '#0284c7',
    paddingVertical: 13,
    borderRadius: 12,
    alignItems: 'center',
  },
  actionText: { color: '#ffffff', fontSize: 13, fontWeight: '800' },
  contactBtn: { marginTop: 12, paddingVertical: 8 },
  contactText: { color: '#fca5a5', fontSize: 13, fontWeight: '600' },
});
