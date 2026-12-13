import { Buffer } from 'buffer';

export interface DecodedBleEcgPacket {
  seq: number;
  sampleRateHz: number;
  leadsOff: boolean;
  samplesMv: number[];
}

/**
 * Unpacks the compact little-endian binary ECG frame sent by `firmware/transport/ble_server.py`.
 * Header (5 bytes): seq (uint16 LE), sampleRateHz (uint16 LE), flags (uint8, bit 0 = leadsOff)
 * Payload: N x int16 LE microvolts -> converted to mV.
 */
export function unpackBleEcgPacket(base64Payload: string): DecodedBleEcgPacket {
  const buf = Buffer.from(base64Payload, 'base64');
  if (buf.length < 5) {
    throw new Error(`BLE ECG packet too short (${buf.length} bytes)`);
  }
  const seq = buf.readUInt16LE(0);
  const sampleRateHz = buf.readUInt16LE(2);
  const flags = buf.readUInt8(4);
  const leadsOff = (flags & 0x01) !== 0;

  const sampleCount = Math.floor((buf.length - 5) / 2);
  const samplesMv: number[] = [];
  for (let i = 0; i < sampleCount; i++) {
    const uv = buf.readInt16LE(5 + i * 2);
    samplesMv.push(uv / 1000.0);
  }
  return { seq, sampleRateHz, leadsOff, samplesMv };
}

/**
 * Generates a realistic PQRST cardiac waveform sample (mV) for phase in [0, 1).
 * Used by built-in Demo Mode when no Raspberry Pi or local server is attached.
 */
export function syntheticPqrstMv(phase: number): number {
  const waves: Array<[number, number, number]> = [
    [0.16, 0.14, 0.025],   // P
    [0.28, -0.12, 0.008],  // Q
    [0.30, 1.35, 0.010],   // R
    [0.325, -0.28, 0.010], // S
    [0.54, 0.30, 0.045],   // T
  ];
  let sum = 0;
  for (const [mu, amp, sigma] of waves) {
    const d = (phase - mu) / sigma;
    sum += amp * Math.exp(-0.5 * d * d);
  }
  return sum;
}
