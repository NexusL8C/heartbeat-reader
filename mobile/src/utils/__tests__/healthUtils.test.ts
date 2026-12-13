import assert from 'node:assert/strict';
import test from 'node:test';
import { Buffer } from 'node:buffer';
import { calculateAgeYears, calculateBodyMetrics } from '../bodyMetrics';
import { derivePersonalizedThresholds } from '../thresholdDefaults';
import { unpackBleEcgPacket } from '../ecgMath';

test('calculateBodyMetrics computes BMI, WHtR, US Navy body fat, BMR, and Max HR', () => {
  const ref = new Date('2026-12-12T12:00:00Z');
  assert.equal(calculateAgeYears('2002-05-14', ref), 24);

  const m = calculateBodyMetrics(
    { dateOfBirth: '2002-05-14', sex: 'male' },
    {
      measuredAt: '2026-12-12T10:00:00Z',
      heightCm: 178,
      weightKg: 75,
      waistCm: 81,
      neckCm: 38,
      restingHr: 64,
    },
    ref
  );

  assert.equal(m.ageYears, 24);
  assert.equal(m.bmi, 23.7);
  assert.equal(m.bmiCategory, 'Normal');
  assert.equal(m.whtr, 0.46);
  assert.equal(m.whtrRisk, 'Healthy');
  assert.ok(m.bodyFatPct !== null && m.bodyFatPct > 10 && m.bodyFatPct < 20);
  assert.equal(m.bmrKcal, 1748);
  assert.equal(m.estimatedMaxHr, 196);
});

test('derivePersonalizedThresholds tightens anaphylaxis trigger for allergic patients', () => {
  const t = derivePersonalizedThresholds(
    {
      fullName: 'Test',
      dateOfBirth: '2000-01-01',
      sex: 'female',
      bloodType: 'A+',
      allergies: ['Peanuts'],
      conditions: [],
      medications: [],
      emergencyContacts: [],
    },
    {
      measuredAt: '2026-12-12T10:00:00Z',
      heightCm: 168,
      weightKg: 60,
      restingHr: 62,
    }
  );

  assert.equal(t.minBpm, 44);
  assert.equal(t.anaphylaxisSpo2, 93);
  assert.ok(t.anaphylaxisBpm <= 118);
});

test('unpackBleEcgPacket decodes Raspberry Pi binary ECG frame accurately', () => {
  // Pack header: seq=7, sr=250, flags=0 + 3 samples (+1250 uV, -300 uV, +140 uV)
  const buf = Buffer.alloc(5 + 6);
  buf.writeUInt16LE(7, 0);
  buf.writeUInt16LE(250, 2);
  buf.writeUInt8(0, 4);
  buf.writeInt16LE(1250, 5);
  buf.writeInt16LE(-300, 7);
  buf.writeInt16LE(140, 9);

  const decoded = unpackBleEcgPacket(buf.toString('base64'));
  assert.equal(decoded.seq, 7);
  assert.equal(decoded.sampleRateHz, 250);
  assert.equal(decoded.leadsOff, false);
  assert.deepEqual(decoded.samplesMv, [1.25, -0.3, 0.14]);
});
