// Tiny fetch wrapper: one place to turn HTTP errors into readable messages.
async function getJson(url) {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(response.status === 404 ? "Not found" : `Request failed (${response.status})`);
  }
  return response.json();
}

export const fetchPatients = () => getJson("/api/patients/");
export const fetchPatient = (id) => getJson(`/api/patients/${id}/`);
