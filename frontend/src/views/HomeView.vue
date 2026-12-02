<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { storeToRefs } from "pinia";
import DropTable from "@/components/feature/DropTable.vue";
import EventDetails from "@/components/feature/EventDetails.vue";
import { useDropsStore } from "@/stores/drops";
import type { DropEvent } from "@/types/domain";

const store = useDropsStore();
const { items, total, loading, error, page, updatedAt } = storeToRefs(store);
const selected = ref<DropEvent | null>(null);
const search = ref<string | null>(store.search);
const pages = computed(() => Math.max(1, Math.ceil(total.value / store.pageSize)));
const first = computed(() => items.value.length ? (page.value - 1) * store.pageSize + 1 : 0);
let timer: ReturnType<typeof setInterval> | undefined;

function clearSearch(): void {
  search.value = "";
  void store.applySearch("");
}

onMounted(() => {
  void store.load();
  timer = setInterval(() => {
    if (page.value === 1 && !loading.value && !document.hidden && !selected.value) {
      void store.load();
    }
  }, 10000);
});
onUnmounted(() => { clearInterval(timer); store.cancel(); });
</script>

<template>
  <div class="app-shell">
    <header class="title-row mb-4">
      <h1 class="text-h5 font-weight-medium">
        Firewall drops
      </h1>
      <v-btn
        variant="text"
        prepend-icon="mdi-refresh"
        :loading="loading"
        @click="store.load()"
      >
        Refresh
      </v-btn>
    </header>
    <v-card>
      <form
        class="log-toolbar pa-4"
        role="search"
        @submit.prevent="store.applySearch(search ?? '')"
      >
        <v-text-field
          v-model="search"
          label="Search logs"
          placeholder="Host, IP, interface or rule"
          prepend-inner-icon="mdi-magnify"
          clearable
          @click:clear="clearSearch"
          @keydown.esc="clearSearch"
        />
        <span class="text-caption muted">Newest first / refreshes every 10s</span>
      </form>
      <v-divider />
      <v-progress-linear
        v-if="loading"
        indeterminate
        color="primary"
        aria-label="Loading firewall drops"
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
            @click="store.load()"
          >
            Retry
          </v-btn>
        </template>
      </v-alert>
      <div
        v-if="error && items.length"
        class="px-4 pb-3 text-caption text-warning"
      >
        Showing the last successful result; data may be stale.
      </div>
      <div
        v-if="!loading && !error && !items.length"
        class="text-center pa-8"
        role="status"
      >
        <h2 class="text-body-1 mb-2">
          No matching firewall drops
        </h2>
        <p class="text-body-2 muted">
          Waiting for logs, or try a different search.
        </p>
      </div>
      <DropTable
        v-if="items.length"
        :items="items"
        @select="selected = $event"
      />
      <div
        v-if="loading && !items.length"
        class="pa-8 text-center muted"
        role="status"
      >
        Loading logs...
      </div>
      <v-divider />
      <footer class="title-row px-4 py-3">
        <div
          class="text-caption muted"
          aria-live="polite"
        >
          {{ first }}-{{ first ? first + items.length - 1 : 0 }} of {{ total.toLocaleString() }} logs
          <span v-if="updatedAt"> / Updated {{ updatedAt }}</span>
          <span v-if="page > 1"> / Auto-refresh paused beyond page 1</span>
        </div>
        <v-pagination
          v-if="pages > 1"
          v-model="page"
          :length="pages"
          :total-visible="4"
          :disabled="loading"
          density="compact"
          @update:model-value="store.load()"
        />
      </footer>
    </v-card>
    <p class="text-caption muted mt-3">
      Times are local to the API container. Ingress: container to network. Egress: network to container.
    </p>
    <EventDetails
      :event="selected"
      @close="selected = null"
    />
  </div>
</template>
