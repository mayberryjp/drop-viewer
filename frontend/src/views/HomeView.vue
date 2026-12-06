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
  updatingVisibility, visibilityError, showHidden, page, updatedAt,
  savingNotes, notesError,
  showSandoAllowed,
} = storeToRefs(store);
const selected = ref<DropEvent | null>(null);
const selectedIds = ref<string[]>([]);
const pendingHide = ref<DropPattern[]>([]);
const noticeVisible = ref(false);
const notice = ref("");
const notesPattern = ref<DropPattern | null>(null);
const notesDraft = ref("");
const search = ref<string | null>(store.search);
const pages = computed(() => Math.max(1, Math.ceil(total.value / store.pageSize)));
const first = computed(() => items.value.length ? (page.value - 1) * store.pageSize + 1 : 0);
const selectedVisible = computed(() => items.value.filter(
  pattern => selectedIds.value.includes(pattern.sample.event_id) && !pattern.hidden,
));
const selectedHidden = computed(() => items.value.filter(
  pattern => selectedIds.value.includes(pattern.sample.event_id) && pattern.hidden,
));
let timer: ReturnType<typeof setInterval> | undefined;

watch(items, () => { selectedIds.value = []; });

function confirmHide(patterns: DropPattern[]): void {
  visibilityError.value = null;
  pendingHide.value = patterns;
}

function closeHide(): void {
  if (!updatingVisibility.value) pendingHide.value = [];
}

async function changeVisibility(patterns: DropPattern[], hidden: boolean): Promise<void> {
  if (await store.changeVisibility(patterns.map(pattern => pattern.sample.event_id), hidden)) {
    pendingHide.value = [];
    selectedIds.value = [];
    selected.value = null;
    notice.value = hidden ? "Patterns hidden. No logs were deleted." : "Patterns restored to view.";
    noticeVisible.value = true;
  }
}

function openNotes(pattern: DropPattern): void {
  store.cancel();
  notesError.value = null;
  notesDraft.value = pattern.notes;
  notesPattern.value = pattern;
}

function closeNotes(): void {
  if (!savingNotes.value) notesPattern.value = null;
}

async function saveNotes(): Promise<void> {
  if (notesPattern.value && await store.saveNotes(notesPattern.value, notesDraft.value)) {
    notesPattern.value = null;
    notice.value = "Investigation notes saved.";
    noticeVisible.value = true;
  }
}

function clearSearch(): void {
  search.value = "";
  void store.applySearch("");
}

onMounted(() => {
  void store.load();
  timer = setInterval(() => {
    if (page.value === 1 && !loading.value && !updatingVisibility.value && !document.hidden
      && !selected.value && !selectedIds.value.length && !pendingHide.value.length
      && !notesPattern.value) {
      void store.load();
    }
  }, 60000);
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
        :disabled="updatingVisibility || pendingHide.length > 0 || notesPattern !== null"
        @click="store.load()"
      >
        Refresh
      </v-btn>
    </header>
    <section aria-label="Drop patterns">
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
          :disabled="updatingVisibility"
          @click:clear="clearSearch"
          @keydown.esc="clearSearch"
        />
        <v-btn
          type="submit"
          variant="tonal"
          :disabled="updatingVisibility"
        >
          Search
        </v-btn>
        <v-btn
          variant="tonal"
          prepend-icon="mdi-eye-off-outline"
          :disabled="!selectedVisible.length || loading || updatingVisibility || pendingHide.length > 0"
          @click="confirmHide(selectedVisible)"
        >
          Hide selected ({{ selectedVisible.length }})
        </v-btn>
        <v-btn
          v-if="showHidden"
          variant="tonal"
          prepend-icon="mdi-eye-outline"
          :disabled="!selectedHidden.length || loading || updatingVisibility || pendingHide.length > 0"
          @click="changeVisibility(selectedHidden, false)"
        >
          Restore selected ({{ selectedHidden.length }})
        </v-btn>
        <v-checkbox
          :model-value="showHidden"
          label="Show hidden"
          hide-details
          :disabled="updatingVisibility || pendingHide.length > 0"
          @update:model-value="store.applyShowHidden($event === true)"
        />
        <span class="text-caption muted">Click column headers to sort / Refreshes every minute</span>
        <v-checkbox
          :model-value="showSandoAllowed"
          label="Show Sando allowed"
          hide-details
          :disabled="updatingVisibility || pendingHide.length > 0"
          @update:model-value="store.applyShowSandoAllowed($event === true)"
        />
      </form>
      <v-divider />
      <v-alert
        v-if="visibilityError && !pendingHide.length"
        type="error"
        variant="tonal"
        class="ma-4"
        role="alert"
      >
        {{ visibilityError }}
      </v-alert>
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
        :disabled="loading || updatingVisibility || pendingHide.length > 0 || notesPattern !== null"
        @select="selected = $event"
        @sort="store.applySort($event)"
        @hide="confirmHide([$event])"
        @restore="changeVisibility([$event], false)"
        @notes="openNotes($event)"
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
          :disabled="loading || updatingVisibility || pendingHide.length > 0"
          density="compact"
          @update:model-value="store.load()"
        />
      </footer>
    </section>
    <p class="text-caption muted mt-3">
      Lower port identifies the inferred destination; client ports and flow direction are combined.
      Equal or missing ports keep the recorded endpoints.
      First/last seen and packet details use the API container's local timezone, not the browser's.
      Details show one sample event; its arrival time is local to the API container.
      Dates and times are shown together. Auto-refresh pauses while selecting patterns or editing notes.
      Hidden patterns and future matching events stay stored. Use Show hidden to view or restore them.
      Click Yes or No in the Notes column to edit investigation notes for a pattern.
    </p>
    <EventDetails
      :event="selected"
      @close="selected = null"
    />
    <v-dialog
      :model-value="pendingHide.length > 0"
      max-width="540"
      aria-label="Confirm hiding patterns"
      :persistent="updatingVisibility"
      @update:model-value="value => { if (!value) closeHide(); }"
    >
      <v-card
        title="Hide patterns?"
        variant="flat"
        class="pa-4"
      >
        <v-card-text>
          Hide {{ pendingHide.length }} pattern(s) from the default view, including future matching
          events. All underlying logs are kept. Use Show hidden to view or restore these patterns.
          <v-alert
            v-if="visibilityError"
            type="error"
            variant="tonal"
            class="mt-4"
            role="alert"
          >
            {{ visibilityError }}
          </v-alert>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn
            :disabled="updatingVisibility"
            @click="closeHide"
          >
            Cancel
          </v-btn>
          <v-btn
            variant="tonal"
            :loading="updatingVisibility"
            @click="changeVisibility(pendingHide, true)"
          >
            Hide patterns
          </v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>
    <v-dialog
      :model-value="notesPattern !== null"
      max-width="720"
      aria-label="Edit investigation notes"
      persistent
    >
      <v-card
        v-if="notesPattern"
        title="Investigation notes"
        variant="flat"
        class="pa-4"
      >
        <form @submit.prevent="saveNotes">
          <v-card-text>
            <p class="mono mb-4">
              {{ notesPattern.client_ip ?? 'Unavailable' }} to
              {{ notesPattern.server_ip ?? 'Unavailable' }}
              / Service port {{ notesPattern.server_port ?? '-' }}
            </p>
            <v-textarea
              v-model="notesDraft"
              label="Investigation notes"
              variant="outlined"
              rows="8"
              auto-grow
              autofocus
              :disabled="savingNotes"
              hint="Saved for this connection pattern, including future events. Clear and save to remove notes."
              persistent-hint
            />
            <v-alert
              v-if="notesError"
              type="error"
              variant="tonal"
              class="mt-4"
              role="alert"
              aria-label="Notes save failed"
            >
              {{ notesError }}
            </v-alert>
          </v-card-text>
          <v-card-actions>
            <v-spacer />
            <v-btn
              :disabled="savingNotes"
              @click="closeNotes"
            >
              Cancel
            </v-btn>
            <v-btn
              type="submit"
              color="primary"
              :loading="savingNotes"
              :disabled="savingNotes"
            >
              Save notes
            </v-btn>
          </v-card-actions>
        </form>
      </v-card>
    </v-dialog>
    <v-snackbar v-model="noticeVisible">
      {{ notice }}
    </v-snackbar>
  </div>
</template>
