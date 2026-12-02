import { defineStore } from "pinia";
import { ref } from "vue";
import { listDrops } from "@/services/drops";
import { errorMessage } from "@/services/api";
import type { DropEvent } from "@/types/domain";

export const useDropsStore = defineStore("drops", () => {
  const items = ref<DropEvent[]>([]);
  const total = ref(0);
  const search = ref("");
  const loading = ref(false);
  const error = ref<string | null>(null);
  const page = ref(1);
  const pageSize = 50;
  const updatedAt = ref<string | null>(null);
  let active: AbortController | null = null;

  async function load(): Promise<void> {
    active?.abort();
    const controller = new AbortController();
    active = controller;
    loading.value = true;
    error.value = null;
    try {
      const result = await listDrops(search.value, pageSize, (page.value - 1) * pageSize, controller.signal);
      if (controller.signal.aborted) return;
      items.value = result.items;
      total.value = result.total;
      updatedAt.value = new Date().toLocaleTimeString();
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
    await load();
  }

  function cancel(): void {
    active?.abort();
    active = null;
    loading.value = false;
  }

  return { items, total, search, loading, error, page, pageSize, updatedAt, load, applySearch, cancel };
});
