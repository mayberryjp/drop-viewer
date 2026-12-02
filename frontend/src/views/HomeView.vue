<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { storeToRefs } from "pinia";
import DropTable from "@/components/feature/DropTable.vue";
import EventDetails from "@/components/feature/EventDetails.vue";
import { useDropsStore } from "@/stores/drops";
import type { DropEvent, DropPattern } from "@/types/domain";

const store = useDropsStore();
const {
  items, total, occurrences, sort, sortDirection, loading, error,
  deleting, deleteError, page, updatedAt,
} = storeToRefs(store);
const selected = ref<DropEvent | null>(null);
const selectedIds = ref<string[]>([]);
const pendingDelete = ref<DropPattern[]>([]);
const deletedNotice = ref(false);
const search = ref<string | null>(store.search);
const pages = computed(() => Math.max(1, Math.ceil(total.value / store.pageSize)));
const first = computed(() => items.value.length ? (page.value - 1) * store.pageSize + 1 : 0);
let timer: ReturnType<typeof setInterval> | undefined;

watch(items, () => { selectedIds.value = []; });

function confirmDelete(patterns: DropPattern[]): void {
  deleteError.value = null;
  pendingDelete.value = patterns;
}

function closeDelete(): void {
  if (!deleting.value) pendingDelete.value = [];
}

async function deleteConfirmed(): Promise<void> {
  if (await store.removePatterns(pendingDelete.value.map(pattern => pattern.sample.event_id))) {
    pendingDelete.value = [];
    selectedIds.value = [];
    selected.value = null;
    deletedNotice.value = true;
  }
}

function clearSearch(): void {
  search.value = "";
  void store.applySearch("");
}

onMounted(() => {
  void store.load();
  timer = setInterval(() => {
    if (page.value === 1 && !loading.value && !deleting.value && !document.hidden
      && !selected.value && !selectedIds.value.length && !pendingDelete.value.length) {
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
        Firewall drop patterns
      </h1>
      <v-btn
        variant="text"
        prepend-icon="mdi-refresh"
        :loading="loading"
        :disabled="deleting || pendingDelete.length > 0"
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
          label="Search patterns"
          placeholder="Host, IP, interface or rule"
          prepend-inner-icon="mdi-magnify"
          clearable
          :disabled="deleting"
          @click:clear="clearSearch"
          @keydown.esc="clearSearch"
        />
        <v-btn
          type="submit"
          variant="tonal"
          :disabled="deleting"
        >
          Search
        </v-btn>
        <v-btn
          color="error"
          variant="tonal"
          prepend-icon="mdi-delete-outline"
          :disabled="!selectedIds.length || loading || deleting"
          @click="confirmDelete(items.filter(pattern => selectedIds.includes(pattern.sample.event_id)))"
        >
          Delete selected ({{ selectedIds.length }})
        </v-btn>
        <span class="text-caption muted">Click column headers to sort / Refreshes every 10s</span>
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
          No matching drop patterns
        </h2>
        <p class="text-body-2 muted">
          Waiting for events, or try a different search.
        </p>
      </div>
      <DropTable
        v-if="items.length"
        v-model:selected-ids="selectedIds"
        :items="items"
        :rank-offset="(page - 1) * store.pageSize"
        :sort="sort"
        :sort-direction="sortDirection"
        :disabled="loading || deleting || pendingDelete.length > 0"
        @select="selected = $event"
        @sort="store.applySort($event)"
        @delete="confirmDelete([$event])"
      />
      <div
        v-if="loading && !items.length"
        class="pa-8 text-center muted"
        role="status"
      >
        Loading patterns...
      </div>
      <v-divider />
      <footer class="title-row px-4 py-3">
        <div
          class="text-caption muted"
          aria-live="polite"
        >
          {{ first }}-{{ first ? first + items.length - 1 : 0 }} of {{ total.toLocaleString() }} patterns
          / {{ occurrences.toLocaleString() }} occurrences
          <span v-if="updatedAt"> / Updated {{ updatedAt }} (API local)</span>
          <span v-if="page > 1"> / Auto-refresh paused beyond page 1</span>
        </div>
        <v-pagination
          v-if="pages > 1"
          v-model="page"
          :length="pages"
          :total-visible="4"
          :disabled="loading || deleting || pendingDelete.length > 0"
          density="compact"
          @update:model-value="store.load()"
        />
      </footer>
    </v-card>
    <p class="text-caption muted mt-3">
      Lower port identifies the inferred destination; client ports and flow direction are combined.
      Equal or missing ports keep the recorded endpoints.
      First/last seen and packet details use the API container's local timezone, not the browser's.
      Details show one sample event; its arrival time is local to the API container.
      Dates and times are shown together. Auto-refresh pauses while selecting patterns.
    </p>
    <EventDetails
      :event="selected"
      @close="selected = null"
    />
    <v-dialog
      :model-value="pendingDelete.length > 0"
      max-width="540"
      aria-label="Confirm pattern deletion"
      :persistent="deleting"
      @update:model-value="value => { if (!value) closeDelete(); }"
    >
      <v-card
        title="Delete patterns?"
        class="pa-4"
      >
        <v-card-text>
          Permanently delete {{ pendingDelete.length }} pattern(s) and all their underlying logs,
          including occurrences hidden by the current search. This cannot be undone.
          New events received after deletion will appear again.
          <v-alert
            v-if="deleteError"
            type="error"
            variant="tonal"
            class="mt-4"
            role="alert"
          >
            {{ deleteError }}
          </v-alert>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn
            :disabled="deleting"
            @click="closeDelete"
          >
            Cancel
          </v-btn>
          <v-btn
            color="error"
            variant="tonal"
            :loading="deleting"
            @click="deleteConfirmed"
          >
            Delete permanently
          </v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>
    <v-snackbar v-model="deletedNotice">
      Patterns and their underlying logs deleted.
    </v-snackbar>
  </div>
</template>
