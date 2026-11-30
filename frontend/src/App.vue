<script setup lang="ts">
import { ref } from "vue";
import PatientList from "./components/PatientList.vue";
import PatientObservations from "./components/PatientObservations.vue";

const selectedId = ref<number | null>(null);
</script>

<template>
  <header>
    <h1>Patients</h1>
    <small>Synthetic data from the public HAPI FHIR sandbox. No real PHI.</small>
  </header>
  <main>
    <PatientList :selected-id="selectedId" @select="selectedId = $event" />
    <PatientObservations v-if="selectedId" :patient-id="selectedId" />
    <p v-else class="hint">Select a patient to see observations.</p>
  </main>
</template>

<style>
body { font-family: system-ui, sans-serif; margin: 1rem 2rem; }
main { display: grid; grid-template-columns: minmax(260px, 1fr) 2fr; gap: 2rem; align-items: start; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: 0.3rem 0.5rem; border-bottom: 1px solid #ddd; }
.error { color: #b00020; }
.hint { color: #666; }
</style>
