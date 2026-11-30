<script setup lang="ts">
import { ref, watch } from "vue";
import { fetchPatient } from "../api";
import type { Observation, PatientDetail } from "../types";

const props = defineProps<{ patientId: number }>();

const patient = ref<PatientDetail | null>(null);
const loading = ref(false);
const error = ref("");

// Re-fetch whenever another patient is selected. The check on patientId drops
// a slow response that arrives after the user already clicked someone else.
watch(
  () => props.patientId,
  async (id) => {
    loading.value = true;
    error.value = "";
    try {
      const data = await fetchPatient(id);
      if (id === props.patientId) patient.value = data;
    } catch (e) {
      if (id === props.patientId) error.value = e instanceof Error ? e.message : String(e);
    } finally {
      if (id === props.patientId) loading.value = false;
    }
  },
  { immediate: true },
);

const formatValue = (o: Observation) =>
  o.value_numeric !== null ? `${Number(o.value_numeric)} ${o.unit}`.trim() : o.value_text || "-";
const formatDate = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "-");
</script>

<template>
  <section>
    <h2>Observations</h2>
    <p v-if="loading">Loading...</p>
    <p v-else-if="error" class="error">{{ error }}</p>
    <template v-else-if="patient">
      <p>
        <strong>{{ [patient.given_name, patient.family_name].filter(Boolean).join(" ") }}</strong>
        <span class="hint"> · FHIR id {{ patient.fhir_id }}</span>
      </p>
      <p v-if="!patient.observations.length" class="hint">No observations for this patient.</p>
      <table v-else>
        <thead>
          <tr><th>Date</th><th>Observation</th><th>Value</th><th>Status</th></tr>
        </thead>
        <tbody>
          <tr v-for="o in patient.observations" :key="o.id">
            <td>{{ formatDate(o.effective_at) }}</td>
            <td :title="`${o.code_system} ${o.code}`">{{ o.display || o.code }}</td>
            <td>{{ formatValue(o) }}</td>
            <td>{{ o.status }}</td>
          </tr>
        </tbody>
      </table>
    </template>
  </section>
</template>
