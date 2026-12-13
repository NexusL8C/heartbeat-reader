import * as Linking from 'expo-linking';
import * as Location from 'expo-location';
import { Platform, Vibration } from 'react-native';
import { AlertEvent, EmergencyContact, TelemetrySnapshot } from '../types/health';

export function triggerEmergencyVibration(): void {
  if (Platform.OS === 'web') return;
  // SOS-like urgent vibration pattern
  Vibration.vibrate([0, 400, 200, 400, 200, 600], true);
}

export function stopEmergencyVibration(): void {
  if (Platform.OS === 'web') return;
  Vibration.cancel();
}

export async function getCurrentGpsLink(): Promise<string | null> {
  try {
    const { status } = await Location.requestForegroundPermissionsAsync();
    if (status !== 'granted') return null;
    const pos = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
    const lat = pos.coords.latitude.toFixed(6);
    const lng = pos.coords.longitude.toFixed(6);
    return `https://maps.google.com/?q=${lat},${lng}`;
  } catch {
    return null;
  }
}

export async function dialPhoneNumber(phone: string): Promise<void> {
  const sanitized = phone.replace(/[^\d+]/g, '');
  const url = `tel:${sanitized}`;
  const supported = await Linking.canOpenURL(url);
  if (supported) {
    await Linking.openURL(url);
  }
}

export async function sendEmergencySms(
  contact: EmergencyContact,
  patientName: string,
  alert: AlertEvent | null,
  telemetry: TelemetrySnapshot | null,
  includeGps: boolean
): Promise<void> {
  const gpsUrl = includeGps ? await getCurrentGpsLink() : null;
  const reason = alert ? `${alert.type} (${alert.severity}): ${alert.message}` : 'Manual SOS Triggered';
  const vitalsStr = telemetry
    ? `HR: ${telemetry.bpm} BPM | SpO2: ${telemetry.spo2}% | Temp: ${telemetry.tempBodyC ?? '--'}°C | Posture: ${telemetry.posture}`
    : 'Vitals unavailable';
  const locationStr = gpsUrl ? `\nLocation: ${gpsUrl}` : '';

  const body = `URGENT VitalGuard Alert for ${patientName || 'Patient'}!\n${reason}\n${vitalsStr}${locationStr}`;
  const sep = Platform.OS === 'ios' ? '&' : '?';
  const smsUrl = `sms:${contact.phone.replace(/[^\d+]/g, '')}${sep}body=${encodeURIComponent(body)}`;
  await Linking.openURL(smsUrl);
}
