import type { BodyMeasurement, ThresholdConfig, UserProfile } from '../types/health';
import { calculateBodyMetrics } from './bodyMetrics';

export const DEFAULT_THRESHOLDS: ThresholdConfig = {
  autoPersonalize: true,
  minBpm: 50,
  maxBpm: 120,
  minSpo2: 92,
  lowTempC: 35.0,
  highTempC: 38.0,
  anaphylaxisBpm: 120,
  anaphylaxisSpo2: 92,
  fallGThreshold: 2.5,
  tempCalibrationOffsetC: 0.6,
};

/**
 * Derives personalized clinical alert thresholds from user age, resting HR,
 * body measurements, and recorded allergies.
 */
export function derivePersonalizedThresholds(
  profile: UserProfile,
  latestMeasurement: BodyMeasurement | null,
  current: ThresholdConfig = DEFAULT_THRESHOLDS
): ThresholdConfig {
  if (!latestMeasurement) {
    return { ...current, autoPersonalize: true };
  }

  const metrics = calculateBodyMetrics(profile, latestMeasurement);
  const restingHr = latestMeasurement.restingHr ?? 68;

  // Lower bound adapts for athletic users with low resting heart rate
  const minBpm = Math.max(40, Math.min(55, Math.round(restingHr - 18)));

  // Resting/ambient tachycardia alert capped around 65% of age-predicted max HR (clamped 105..135)
  const ageBasedAlert = metrics.estimatedMaxHr ? Math.round(metrics.estimatedMaxHr * 0.63) : 120;
  const maxBpm = Math.max(105, Math.min(135, ageBasedAlert));

  // Users with documented severe allergies get slightly more sensitive anaphylaxis combo trigger
  const hasAllergies = (profile.allergies?.length ?? 0) > 0;
  const anaphylaxisBpm = hasAllergies ? Math.min(maxBpm, 118) : maxBpm;
  const anaphylaxisSpo2 = hasAllergies ? 93 : 92;

  return {
    ...current,
    autoPersonalize: true,
    minBpm,
    maxBpm,
    minSpo2: 92,
    lowTempC: 35.0,
    highTempC: 38.0,
    anaphylaxisBpm,
    anaphylaxisSpo2,
  };
}
