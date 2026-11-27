<script setup>
import { onMounted, ref } from "vue";
import { fetchPatients } from "../api";

defineProps({ selectedId: Number });
const emit = defineEmits(["select"]);

const patients = ref([]);
const loading = ref(true);
const error = ref("");

onMounted(async () => {
  try {
    patients.value = await fetchPatients();
  } catch (e) {
    error.value = e.message;
  } finally {
    loading.value = false;
  }
});

const fullName = (p) => [p.given_name, p.family_name].filter(Boolean).join(" ") || "(no name)";
</script>

<template>
  <section>
    <h2>List</h2>
    <p v-if="loading">Loading...</p>
    <p v-else-if="error" class="error">{{ error }}</p>
    <p v-else-if="!patients.length" class="hint">
      No patients yet. Run the import command (see README).
    </p>
    <ul v-else class="patients">
      <li
        v-for="p in patients"
        :key="p.id"
        :class="{ active: p.id === selectedId }"
        @click="emit('select', p.id)"
      >
        <strong>{{ fullName(p) }}</strong>
        <span class="hint">
          {{ p.gender }} · {{ p.birth_date || "birth date unknown" }} ·
          {{ p.observation_count }} obs
        </span>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.patients { list-style: none; padding: 0; }
.patients li { padding: 0.4rem; cursor: pointer; display: flex; flex-direction: column; }
.patients li:hover, .patients li.active { background: #eef3ff; }
</style>
