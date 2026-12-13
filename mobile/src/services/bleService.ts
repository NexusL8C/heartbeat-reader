import { Buffer } from 'buffer';
import { AlertEvent, BleDeviceInfo, EcgChunk, TelemetrySnapshot, ThresholdConfig } from '../types/health';
import { unpackBleEcgPacket } from '../utils/ecgMath';

export const BLE_SERVICE_UUID = '12340000-1234-5678-1234-56789abcdef0';
export const BLE_VITALS_CHAR_UUID = '12340001-1234-5678-1234-56789abcdef0';
export const BLE_ECG_CHAR_UUID = '12340002-1234-5678-1234-56789abcdef0';
export const BLE_ALERT_CHAR_UUID = '12340003-1234-5678-1234-56789abcdef0';
export const BLE_CONFIG_CHAR_UUID = '12340004-1234-5678-1234-56789abcdef0';

interface BleCallbacks {
  onTelemetry: (snap: TelemetrySnapshot) => void;
  onEcg: (chunk: EcgChunk) => void;
  onAlert: (alert: AlertEvent) => void;
  onDisconnect: () => void;
}

class BleService {
  private manager: any = null;
  private connectedDevice: any = null;
  private subscriptions: Array<{ remove: () => void }> = [];

  private getManager(): any {
    if (this.manager) return this.manager;
    try {
      // Lazy-require so Expo Go never crashes when native BLE module isn't linked
      // eslint-disable-next-line @typescript-eslint/no-var-requires
      const { BleManager } = require('react-native-ble-plx');
      this.manager = new BleManager();
      return this.manager;
    } catch {
      throw new Error(
        'Native Bluetooth (react-native-ble-plx) requires an Expo Development Build (not Expo Go). Use AWS Cloud, Local Wi-Fi, or Demo Mode in Expo Go.'
      );
    }
  }

  isBleAvailable(): boolean {
    try {
      this.getManager();
      return true;
    } catch {
      return false;
    }
  }

  async scanDevices(onDeviceFound: (dev: BleDeviceInfo) => void, durationMs = 7000): Promise<void> {
    const mgr = this.getManager();
    const seen = new Set<string>();

    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        try {
          mgr.stopDeviceScan();
        } catch {
          // ignore
        }
        resolve();
      }, durationMs);

      mgr.startDeviceScan(null, { allowDuplicates: false }, (error: any, device: any) => {
        if (error) {
          clearTimeout(timeout);
          reject(new Error(error.message || 'BLE scan failed'));
          return;
        }
        if (!device || seen.has(device.id)) return;
        const name: string = device.name || device.localName || '';
        const matchesService = (device.serviceUUIDs || []).some(
          (u: string) => u.toLowerCase() === BLE_SERVICE_UUID
        );
        if (matchesService || name.toLowerCase().includes('vitalguard') || name.toLowerCase().includes('raspberry')) {
          seen.add(device.id);
          onDeviceFound({
            id: device.id,
            name: name || 'VitalGuard Sensor',
            rssi: device.rssi ?? null,
          });
        }
      });
    });
  }

  stopScan(): void {
    try {
      this.manager?.stopDeviceScan();
    } catch {
      // ignore
    }
  }

  async connect(deviceId: string, callbacks: BleCallbacks): Promise<string> {
    const mgr = this.getManager();
    await this.disconnect();

    let device = await mgr.connectToDevice(deviceId, { autoConnect: false });
    try {
      device = await device.requestMTU(247);
    } catch {
      // iOS negotiates MTU automatically
    }
    device = await device.discoverAllServicesAndCharacteristics();
    this.connectedDevice = device;

    const disconnectSub = mgr.onDeviceDisconnected(device.id, () => {
      this.connectedDevice = null;
      callbacks.onDisconnect();
    });
    this.subscriptions.push(disconnectSub);

    // 1. Subscribe to Vitals Telemetry JSON (1 Hz)
    const vitalsSub = device.monitorCharacteristicForService(
      BLE_SERVICE_UUID,
      BLE_VITALS_CHAR_UUID,
      (err: any, char: any) => {
        if (err || !char?.value) return;
        try {
          const text = Buffer.from(char.value, 'base64').toString('utf-8');
          const snap = JSON.parse(text) as TelemetrySnapshot;
          callbacks.onTelemetry(snap);
        } catch {
          // skip malformed packet
        }
      }
    );
    this.subscriptions.push(vitalsSub);

    // 2. Subscribe to Compact Binary ECG Stream (10 Hz)
    const ecgSub = device.monitorCharacteristicForService(
      BLE_SERVICE_UUID,
      BLE_ECG_CHAR_UUID,
      (err: any, char: any) => {
        if (err || !char?.value) return;
        try {
          const decoded = unpackBleEcgPacket(char.value);
          callbacks.onEcg({
            deviceId: device.name || device.id,
            timestamp: Date.now() / 1000,
            sampleRateHz: decoded.sampleRateHz,
            leadsOff: decoded.leadsOff,
            samplesMv: decoded.samplesMv,
          });
        } catch {
          // skip malformed packet
        }
      }
    );
    this.subscriptions.push(ecgSub);

    // 3. Subscribe to Critical Alerts
    const alertSub = device.monitorCharacteristicForService(
      BLE_SERVICE_UUID,
      BLE_ALERT_CHAR_UUID,
      (err: any, char: any) => {
        if (err || !char?.value) return;
        try {
          const text = Buffer.from(char.value, 'base64').toString('utf-8');
          const alert = JSON.parse(text) as AlertEvent;
          callbacks.onAlert(alert);
        } catch {
          // ignore
        }
      }
    );
    this.subscriptions.push(alertSub);

    return device.name || device.id;
  }

  async writeThresholds(thresholds: ThresholdConfig): Promise<boolean> {
    if (!this.connectedDevice) return false;
    try {
      const payload = Buffer.from(JSON.stringify(thresholds), 'utf-8').toString('base64');
      await this.connectedDevice.writeCharacteristicWithResponseForService(
        BLE_SERVICE_UUID,
        BLE_CONFIG_CHAR_UUID,
        payload
      );
      return true;
    } catch {
      return false;
    }
  }

  async disconnect(): Promise<void> {
    for (const sub of this.subscriptions) {
      try {
        sub.remove();
      } catch {
        // ignore
      }
    }
    this.subscriptions = [];
    if (this.connectedDevice) {
      try {
        await this.connectedDevice.cancelConnection();
      } catch {
        // ignore
      }
      this.connectedDevice = null;
    }
  }

  isConnected(): boolean {
    return this.connectedDevice !== null;
  }
}

export const bleService = new BleService();
