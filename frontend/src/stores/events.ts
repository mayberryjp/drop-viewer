import { defineStore } from "pinia";
import { ref } from "vue";
import { listDropEvents } from "@/services/drops";
import { errorMessage } from "@/services/api";
import { formatDateTime } from "@/services/time";
import type { DropEvent } from "@/types/domain";

export const useEventsStore = defineStore("events", () => {
  const items = ref<DropEvent[]>([]);
  const total = ref(0);
  const search = ref("");
  const showSandoAllowed = ref(false);
  const page = ref(1);
  const pageSize = 50;
  const loading = ref(false);
  const error = ref<string | null>(null);
  const updatedAt = ref<string | null>(null);
  let active: AbortController | null = null;

  async function load(): Promise<void> {
    active?.abort();
    const controller = new AbortController();
    active = controller;
    loading.value = true;
    error.value = null;
    try {
      const result = await listDropEvents(
        search.value, pageSize, (page.value - 1) * pageSize, controller.signal,
        showSandoAllowed.value,
      );
      if (controller.signal.aborted) return;
      items.value = result.items;
      total.value = result.total;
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
    updatedAt.value = null;
    await load();
  }

  function cancel(): void {
    active?.abort();
    active = null;
    loading.value = false;
  }

  async function applyShowSandoAllowed(value: boolean): Promise<void> {
    showSandoAllowed.value = value;
    await applySearch(search.value);
  }

  return {
    items, total, search, showSandoAllowed, page, pageSize, loading, error, updatedAt,
    load, applySearch, applyShowSandoAllowed, cancel,
  };
});
