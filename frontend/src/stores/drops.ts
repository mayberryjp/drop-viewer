import { defineStore } from "pinia";
import { ref } from "vue";
import { setPatternsHidden, listDrops } from "@/services/drops";
import { errorMessage } from "@/services/api";
import { formatDateTime } from "@/services/time";
import type { DropPattern, PatternSort, SortDirection } from "@/types/domain";

export const useDropsStore = defineStore("drops", () => {
  const items = ref<DropPattern[]>([]);
  const total = ref(0);
  const occurrences = ref(0);
  const sort = ref<PatternSort>("count");
  const sortDirection = ref<SortDirection>("desc");
  const search = ref("");
  const loading = ref(false);
  const error = ref<string | null>(null);
  const updatingVisibility = ref(false);
  const visibilityError = ref<string | null>(null);
  const showHidden = ref(false);
  const page = ref(1);
  const pageSize = 50;
  const updatedAt = ref<string | null>(null);
  let active: AbortController | null = null;

  async function load(): Promise<void> {
    if (updatingVisibility.value) return;
    active?.abort();
    const controller = new AbortController();
    active = controller;
    loading.value = true;
    error.value = null;
    try {
      const result = await listDrops(
        search.value, pageSize, (page.value - 1) * pageSize, controller.signal,
        sort.value, sortDirection.value, showHidden.value,
      );
      if (controller.signal.aborted) return;
      items.value = result.items;
      total.value = result.total;
      occurrences.value = result.summary.total;
      updatedAt.value = formatDateTime(result.server_time);
    } catch (cause) {
      if (!controller.signal.aborted) error.value = errorMessage(cause);
    } finally {
      if (active === controller) loading.value = false;
    }
  }

  async function applySearch(value: string): Promise<void> {
    search.value = value;
    page.value = 1;
    items.value = [];
    total.value = 0;
    occurrences.value = 0;
    await load();
  }

  async function applySort(value: PatternSort): Promise<void> {
    sortDirection.value = sort.value === value
      ? (sortDirection.value === "desc" ? "asc" : "desc")
      : (["count", "first_seen", "last_seen"].includes(value) ? "desc" : "asc");
    sort.value = value;
    await applySearch(search.value);
  }

  async function applyShowHidden(value: boolean): Promise<void> {
    showHidden.value = value;
    await applySearch(search.value);
  }

  async function changeVisibility(sampleEventIds: string[], hidden: boolean): Promise<boolean> {
    if (updatingVisibility.value) return false;
    cancel();
    updatingVisibility.value = true;
    visibilityError.value = null;
    try {
      await setPatternsHidden(sampleEventIds, hidden);
    } catch (cause) {
      visibilityError.value = errorMessage(cause);
      return false;
    } finally {
      updatingVisibility.value = false;
    }
    items.value = [];
    page.value = 1;
    await load();
    return true;
  }

  function cancel(): void {
    active?.abort();
    active = null;
    loading.value = false;
  }

  return {
    items, total, occurrences, sort, sortDirection, search, loading, error,
    updatingVisibility, visibilityError, showHidden, page, pageSize, updatedAt,
    load, applySearch, applySort, applyShowHidden, changeVisibility, cancel,
  };
});
