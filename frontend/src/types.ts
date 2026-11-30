// Mirrors the backend serializers (patients/serializers.py).

export type Gender = "male" | "female" | "other" | "unknown";

export interface PatientSummary {
  id: number;
  fhir_id: string;
  family_name: string;
  given_name: string;
  gender: Gender;
  birth_date: string | null; // ISO date
  observation_count: number;
}

export interface Observation {
  id: number;
  fhir_id: string;
  status: string;
  code_system: string;
  code: string;
  display: string;
  value_numeric: string | null; // DRF sends Decimal as string to keep precision
  value_text: string;
  unit: string;
  effective_at: string | null; // ISO datetime
}

export interface PatientDetail extends Omit<PatientSummary, "observation_count"> {
  imported_at: string;
  observations: Observation[];
}
