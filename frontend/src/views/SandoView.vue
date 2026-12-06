<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";
import { errorMessage } from "@/services/api";
import { getSandoStatus } from "@/services/sando";
import { formatDateTime } from "@/services/time";
import type { SandoEndpointStatus, SandoStatusResponse } from "@/types/domain";

const result = ref<SandoStatusResponse | null>(null);
const loading = ref(false);
const error = ref<string | null>(null);
let active: AbortController | null = null;
let timer: ReturnType<typeof setInterval> | undefined;

function endpointState(endpoint: SandoEndpointStatus): string {
  if (endpoint.error) return endpoint.cached ? "Failed (using cached list)" : "Failed (no cached list)";
  if (endpoint.last_sync) return "Synced";
  return endpoint.cached ? "Cached (not checked yet)" : "Waiting for first sync";
}

async function load(): Promise<void> {
  active?.abort();
  const controller = new AbortController();
  active = controller;
  loading.value = true;
  error.value = null;
  try {
    const status = await getSandoStatus(controller.signal);
    if (!controller.signal.aborted) result.value = status;
  } catch (cause) {
    if (!controller.signal.aborted) error.value = errorMessage(cause);
  } finally {
    if (active === controller) loading.value = false;
  }
}

onMounted(() => {
  void load();
  timer = setInterval(() => {
    if (!loading.value && !document.hidden) void load();
  }, 60000);
});
onUnmounted(() => {
  clearInterval(timer);
  active?.abort();
});
</script>

<template>
  <div class="app-shell">
    <header class="title-row mb-4">
      <h1 class="text-h5 font-weight-medium">
        Sando import status
      </h1>
      <v-btn
        variant="text"
        prepend-icon="mdi-refresh"
        :loading="loading"
        @click="load()"
      >
        Refresh
      </v-btn>
    </header>
    <p class="text-body-2 muted mb-4">
      Sando policy and localhost imports run every minute. Unchanged ETags reuse cached data.
      This page refreshes status every minute; Refresh does not trigger an import.
    </p>
    <section aria-label="Sando imports">
      <v-progress-linear
        v-if="loading"
        indeterminate
        color="primary"
        aria-label="Loading Sando import status"
      />
      <v-alert
        v-if="error"
        type="error"
        variant="tonal"
        class="ma-4"
        role="alert"
      >
        {{ error }}
        <template #append>
          <v-btn
            variant="text"
            @click="load()"
          >
            Retry
          </v-btn>
        </template>
      </v-alert>
      <p
        v-if="error && result"
        class="px-4 text-caption text-warning"
      >
        Showing the last successful result; data may be stale.
      </p>
      <v-alert
        v-if="result?.reclassification_error"
        type="error"
        variant="tonal"
        class="ma-4"
        role="alert"
      >
        Historical drop classification failed: {{ result.reclassification_error }}
        Cached lists remain active for new drops; history will retry on the next import.
      </v-alert>
      <v-alert
        v-if="result?.reclassifying"
        type="info"
        variant="tonal"
        class="ma-4"
        role="status"
      >
        Reclassifying stored drops in batches. New drops use the latest cached lists.
      </v-alert>
      <v-table
        v-if="result?.items.length"
        aria-label="Sando endpoint imports"
      >
        <thead>
          <tr>
            <th scope="col">
              Endpoint
            </th>
            <th scope="col">
              Last sync (API local)
            </th>
            <th scope="col">
              Ignore-list entries
            </th>
            <th scope="col">
              Last attempt (API local)
            </th>
            <th scope="col">
              Status
            </th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="endpoint in result.items"
            :key="endpoint.url"
          >
            <td class="mono">
              {{ endpoint.url }}
            </td>
            <td class="mono">
              {{ endpoint.last_sync ? formatDateTime(endpoint.last_sync) : endpoint.cached ? 'Not recorded' : 'Never' }}
              <div
                v-if="endpoint.localhosts"
                class="text-caption"
              >
                Hosts: {{ endpoint.localhosts.last_sync ? formatDateTime(endpoint.localhosts.last_sync) : 'Never' }}
              </div>
            </td>
            <td>
              {{ endpoint.entry_count.toLocaleString() }}
              <div
                v-if="endpoint.localhosts"
                class="text-caption"
              >
                Hosts: {{ endpoint.localhosts.entry_count.toLocaleString() }}
              </div>
            </td>
            <td class="mono">
              {{ endpoint.last_attempt ? formatDateTime(endpoint.last_attempt) : 'Never' }}
              <div
                v-if="endpoint.localhosts"
                class="text-caption"
              >
                Hosts: {{ endpoint.localhosts.last_attempt ? formatDateTime(endpoint.localhosts.last_attempt) : 'Never' }}
              </div>
            </td>
            <td>
              <div>{{ endpointState(endpoint) }}</div>
              <div
                v-if="endpoint.error"
                class="text-caption text-error"
              >
                {{ endpoint.error }}
              </div>
              <template v-if="endpoint.localhosts">
                <div class="text-caption">
                  Hosts: {{ endpointState(endpoint.localhosts) }}
                </div>
                <div
                  v-if="endpoint.localhosts.error"
                  class="text-caption text-error"
                >
                  {{ endpoint.localhosts.error }}
                </div>
              </template>
            </td>
          </tr>
        </tbody>
      </v-table>
      <div
        v-if="result && !result.items.length"
        class="pa-8 text-center"
        role="status"
      >
        No Sando endpoints configured. Set SANDO_URLS on the backend.
      </div>
      <div
        v-if="loading && !result"
        class="pa-8 text-center muted"
        role="status"
      >
        Loading Sando import status...
      </div>
      <footer
        v-if="result"
        class="px-4 py-3 text-caption muted"
      >
        Updated {{ formatDateTime(result.server_time) }} (API local).
        Last sync includes successful unchanged-data (304) checks.
      </footer>
    </section>
  </div>
</template>
