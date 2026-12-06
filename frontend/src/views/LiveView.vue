<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { storeToRefs } from "pinia";
import EventTable from "@/components/feature/EventTable.vue";
import EventDetails from "@/components/feature/EventDetails.vue";
import { useEventsStore } from "@/stores/events";
import type { DropEvent } from "@/types/domain";

const store = useEventsStore();
const { items, total, page, loading, error, updatedAt, showSandoAllowed } = storeToRefs(store);
const search = ref<string | null>(store.search);
const paused = ref(false);
const selected = ref<DropEvent | null>(null);
const pages = computed(() => Math.max(1, Math.ceil(total.value / store.pageSize)));
const first = computed(() => items.value.length ? (page.value - 1) * store.pageSize + 1 : 0);
let timer: ReturnType<typeof setInterval> | undefined;

function clearSearch(): void {
  search.value = "";
  void store.applySearch("");
}

function toggleLive(): void {
  paused.value = !paused.value;
  if (!paused.value) {
    page.value = 1;
    void store.load();
  }
}

onMounted(() => {
  void store.load();
  timer = setInterval(() => {
    if (!paused.value && page.value === 1 && !loading.value && !document.hidden) {
      void store.load();
    }
  }, 2000);
});
onUnmounted(() => { clearInterval(timer); store.cancel(); });
</script>

<template>
  <div class="app-shell">
    <header class="title-row mb-4">
      <h1 class="text-h5 font-weight-medium">
        Live firewall drops
      </h1>
      <div class="d-flex ga-2">
        <v-btn
          variant="tonal"
          :prepend-icon="paused ? 'mdi-play' : 'mdi-pause'"
          @click="toggleLive"
        >
          {{ paused ? 'Resume live' : 'Pause live' }}
        </v-btn>
        <v-btn
          variant="text"
          prepend-icon="mdi-refresh"
          :loading="loading"
          @click="store.load()"
        >
          Refresh
        </v-btn>
      </div>
    </header>
    <p class="text-body-2 muted mb-4">
      Individual events, newest arrivals first. No grouping or deduplication in this view.
      Includes hidden patterns. Refreshes every two seconds on page one while this browser tab is visible.
      Sando-allowed events are excluded unless enabled below.
    </p>
    <section aria-label="Drop events">
      <form
        class="log-toolbar pa-4"
        role="search"
        @submit.prevent="store.applySearch(search ?? '')"
      >
        <v-text-field
          v-model="search"
          label="Search drops"
          placeholder="Host, IP, interface, rule or event ID"
          prepend-inner-icon="mdi-magnify"
          clearable
          @click:clear="clearSearch"
          @keydown.esc="clearSearch"
        />
        <v-btn
          type="submit"
          variant="tonal"
        >
          Search
        </v-btn>
        <span
          class="text-caption muted"
          role="status"
        >
          {{ paused ? 'Live updates paused' : page > 1 ? 'Live updates paused beyond page one' : 'Live / 2-second refresh' }}
        </span>
        <v-checkbox
          :model-value="showSandoAllowed"
          label="Show Sando allowed"
          hide-details
          @update:model-value="store.applyShowSandoAllowed($event === true)"
        />
      </form>
      <v-divider />
      <v-progress-linear
        v-if="loading"
        indeterminate
        color="primary"
        aria-label="Loading individual drops"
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
      <EventTable
        v-if="items.length"
        :items="items"
        @select="selected = $event"
      />
      <div
        v-if="!loading && !error && !items.length"
        class="text-center pa-8"
        role="status"
      >
        <h2 class="text-body-1 mb-2">
          No matching drops
        </h2>
        <p class="text-body-2 muted">
          Waiting for events, or try a different search.
        </p>
      </div>
      <div
        v-if="loading && !items.length"
        class="pa-8 text-center muted"
        role="status"
      >
        Loading drops...
      </div>
      <v-divider />
      <footer class="title-row px-4 py-3">
        <div class="text-caption muted">
          {{ first }}-{{ first ? first + items.length - 1 : 0 }} of {{ total.toLocaleString() }} events
          <span v-if="updatedAt"> / Updated {{ updatedAt }} (API local)</span>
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
    </section>
    <EventDetails
      :event="selected"
      @close="selected = null"
    />
  </div>
</template>
