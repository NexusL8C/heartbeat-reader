import type { BodyMeasurement, DerivedBodyMetrics, UserProfile } from '../types/health';

export function calculateAgeYears(dateOfBirth?: string, referenceDate: Date = new Date()): number | null {
  if (!dateOfBirth) return null;
  const parts = dateOfBirth.split('-').map(Number);
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return null;
  const [year, month, day] = parts;
  let age = referenceDate.getFullYear() - year;
  const monthDiff = referenceDate.getMonth() + 1 - month;
  if (monthDiff < 0 || (monthDiff === 0 && referenceDate.getDate() < day)) {
    age -= 1;
  }
  return age >= 0 && age <= 125 ? age : null;
}

export function classifyBmi(bmi: number): DerivedBodyMetrics['bmiCategory'] {
  if (bmi < 18.5) return 'Underweight';
  if (bmi < 25) return 'Normal';
  if (bmi < 30) return 'Overweight';
  return 'Obese';
}

export function classifyWhtr(whtr: number): DerivedBodyMetrics['whtrRisk'] {
  if (whtr < 0.5) return 'Healthy';
  if (whtr < 0.6) return 'Elevated';
  return 'High';
}

/**
 * Computes BMI, Waist-to-Height Ratio, US Navy Body Fat %, Mifflin-St Jeor BMR,
 * and age-predicted max heart rates from user profile + latest body measurement.
 */
export function calculateBodyMetrics(
  profile: Pick<UserProfile, 'dateOfBirth' | 'sex'>,
  measurement: BodyMeasurement,
  referenceDate: Date = new Date()
): DerivedBodyMetrics {
  const heightM = measurement.heightCm / 100;
  const bmiRaw = heightM > 0 ? measurement.weightKg / (heightM * heightM) : 0;
  const bmi = Math.round(bmiRaw * 10) / 10;

  const ageYears = calculateAgeYears(profile.dateOfBirth, referenceDate);

  // Waist-to-Height Ratio
  let whtr: number | null = null;
  let whtrRisk: DerivedBodyMetrics['whtrRisk'] = null;
  if (measurement.waistCm && measurement.heightCm > 0) {
    whtr = Math.round((measurement.waistCm / measurement.heightCm) * 100) / 100;
    whtrRisk = classifyWhtr(whtr);
  }

  // US Navy Body Fat % (metric cm formulas)
  let bodyFatPct: number | null = null;
  if (measurement.heightCm > 0 && measurement.waistCm && measurement.neckCm) {
    if (profile.sex === 'male' && measurement.waistCm > measurement.neckCm) {
      const denom =
        1.0324 -
        0.19077 * Math.log10(measurement.waistCm - measurement.neckCm) +
        0.15456 * Math.log10(measurement.heightCm);
      if (denom > 0) {
        const bf = 495 / denom - 450;
        if (bf >= 2 && bf <= 65) bodyFatPct = Math.round(bf * 10) / 10;
      }
    } else if (
      profile.sex === 'female' &&
      measurement.hipCm &&
      measurement.waistCm + measurement.hipCm > measurement.neckCm
    ) {
      const denom =
        1.29579 -
        0.35004 * Math.log10(measurement.waistCm + measurement.hipCm - measurement.neckCm) +
        0.221 * Math.log10(measurement.heightCm);
      if (denom > 0) {
        const bf = 495 / denom - 450;
        if (bf >= 5 && bf <= 68) bodyFatPct = Math.round(bf * 10) / 10;
      }
    }
  }

  // Mifflin-St Jeor BMR (kcal/day)
  let bmrKcal: number | null = null;
  if (ageYears !== null && measurement.heightCm > 0 && measurement.weightKg > 0) {
    const sexConstant = profile.sex === 'male' ? 5 : -161;
    bmrKcal = Math.round(10 * measurement.weightKg + 6.25 * measurement.heightCm - 5 * ageYears + sexConstant);
  }

  const estimatedMaxHr = ageYears !== null ? Math.max(110, 220 - ageYears) : null;
  const tanakaMaxHr = ageYears !== null ? Math.round(208 - 0.7 * ageYears) : null;

  return {
    ageYears,
    bmi,
    bmiCategory: classifyBmi(bmi),
    whtr,
    whtrRisk,
    bodyFatPct,
    bmrKcal,
    estimatedMaxHr,
    tanakaMaxHr,
  };
}
