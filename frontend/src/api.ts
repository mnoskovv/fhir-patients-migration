import type { PatientDetail, PatientSummary } from "./types";

// Tiny fetch wrapper: one place to turn HTTP errors into readable messages.
async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(response.status === 404 ? "Not found" : `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export const fetchPatients = () => getJson<PatientSummary[]>("/api/patients/");
export const fetchPatient = (id: number) => getJson<PatientDetail>(`/api/patients/${id}/`);
