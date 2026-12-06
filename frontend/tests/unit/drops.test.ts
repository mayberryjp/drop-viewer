import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { mount } from "@vue/test-utils";
import { useDropsStore } from "@/stores/drops";
import { setPatternsHidden, listDrops, savePatternNotes } from "@/services/drops";
import { formatTime } from "@/services/time";
import DropTable from "@/components/feature/DropTable.vue";
import type { DropEvent, DropPattern, PatternResponse } from "@/types/domain";

vi.mock("@/services/drops", () => ({
  listDrops: vi.fn(), setPatternsHidden: vi.fn(), savePatternNotes: vi.fn(),
}));
const list = vi.mocked(listDrops);
const setHidden = vi.mocked(setPatternsHidden);
const saveNotes = vi.mocked(savePatternNotes);
const event: DropEvent = {
  event_id: "ea39c6c0-7de7-47cb-b8d7-258978501edf",
  timestamp: "2026-12-02T09:00:00.123456789Z",
  timestamp_local: "2026-12-02T18:00:00.123456789+09:00",
  received_at: "2026-12-02T18:00:00.123456+09:00",
  hostname: "docker-host-01",
  interface: "veth_app",
  action: "DROP",
  direction: "ingress",
  ip_version: 6,
  source: { ip: "2001:db8::1", port: 0 },
  destination: { ip: null, port: null },
  protocol: 6,
  sando_allowed: false,
  tcp_flags: ["SYN"],
  packet_bytes: 60,
  rule_id: "default",
  policy_generation: 1,
  reason: "default-deny",
};
const pattern: DropPattern = {
  hidden: false,
  sando_allowed: false,
  notes: "",
  client_ip: "2001:db8::1", server_ip: null, server_port: 0,
  count: 1500, first_seen: "2026-12-01T18:00:00.123456789+09:00",
  last_seen: event.timestamp_local, sample: event,
};
const result: PatternResponse = {
  status: "ok", items: [pattern], total: 101,
  server_time: "2026-12-03T08:01:02.123456+09:00",
  summary: { total: 2000, dropped: 1999, would_drop: 1, hosts: 2 },
};

beforeEach(() => {
  setActivePinia(createPinia());
  list.mockReset();
  setHidden.mockReset();
  saveNotes.mockReset();
});

describe("drop store", () => {
  it("requests explicit pagination and resets search to page one", async () => {
    list.mockResolvedValue(result);
    const store = useDropsStore();
    store.page = 3;
    await store.load();
    expect(list).toHaveBeenLastCalledWith(store.search, 50, 100, expect.any(AbortSignal), "count", "desc", false, false);
    await store.applySearch("host");
    expect(store.page).toBe(1);
    expect(store.items).toEqual([pattern]);
    expect(store.total).toBe(101);
    expect(store.occurrences).toBe(2000);
    expect(store.updatedAt).toBe("2026-12-03 08:01:02");
    expect(store.loading).toBe(false);
  });

  it("shows a failure without silently replacing last successful data", async () => {
    list.mockResolvedValueOnce(result).mockRejectedValueOnce(new Error("Connection failed"));
    const store = useDropsStore();
    await store.load();
    await store.load();
    expect(store.error).toBe("Connection failed");
    expect(store.items).toEqual([pattern]);
    expect(store.loading).toBe(false);
  });

  it("does not allow a stale request to overwrite newer results", async () => {
    let resolveOld: ((value: PatternResponse) => void) | undefined;
    list.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
    list.mockResolvedValueOnce({ ...result, items: [], total: 0 });
    const store = useDropsStore();
    const old = store.load();
    await store.load();
    resolveOld?.(result);
    await old;
    expect(store.items).toEqual([]);
    expect(store.error).toBeNull();
  });

  it("requests server-side recency sorting and resets pagination", async () => {
    list.mockResolvedValue(result);
    const store = useDropsStore();
    store.page = 3;
    store.search = "host";
    await store.applySort("last_seen");
    expect(store.page).toBe(1);
    expect(store.sort).toBe("last_seen");
    expect(list).toHaveBeenLastCalledWith("host", 50, 0, expect.any(AbortSignal), "last_seen", "desc", false, false);
    await store.applySort("last_seen");
    expect(list).toHaveBeenLastCalledWith("host", 50, 0, expect.any(AbortSignal), "last_seen", "asc", false, false);
  });

  it("hides selected patterns and reloads page one with updated totals", async () => {
    list.mockResolvedValueOnce(result).mockResolvedValueOnce({
      ...result, items: [], total: 0, summary: { ...result.summary, total: 0 },
    });
    setHidden.mockResolvedValue(1);
    const store = useDropsStore();
    store.page = 3;
    await store.load();
    expect(await store.changeVisibility([event.event_id], true)).toBe(true);
    expect(setHidden).toHaveBeenCalledWith([event.event_id], true);
    expect(store.page).toBe(1);
    expect(store.total).toBe(0);
    expect(store.occurrences).toBe(0);
    expect(store.updatingVisibility).toBe(false);
  });

  it("keeps records and selection retryable when hiding fails", async () => {
    list.mockResolvedValue(result);
    setHidden.mockRejectedValue(new Error("Hide failed"));
    const store = useDropsStore();
    await store.load();
    expect(await store.changeVisibility([event.event_id], true)).toBe(false);
    expect(store.visibilityError).toBe("Hide failed");
    expect(store.items).toEqual([pattern]);
    expect(store.updatingVisibility).toBe(false);
  });

  it("shows hidden patterns from page one and restores them without changing the filter", async () => {
    list.mockResolvedValue({ ...result, items: [{ ...pattern, hidden: true }] });
    setHidden.mockResolvedValue(1);
    const store = useDropsStore();
    store.page = 3;
    await store.applyShowHidden(true);
    expect(store.page).toBe(1);
    expect(list).toHaveBeenLastCalledWith("", 50, 0, expect.any(AbortSignal), "count", "desc", true, false);
    expect(await store.changeVisibility([event.event_id], false)).toBe(true);
    expect(setHidden).toHaveBeenCalledWith([event.event_id], false);
    expect(store.showHidden).toBe(true);
    await store.applyShowHidden(false);
    expect(list).toHaveBeenLastCalledWith("", 50, 0, expect.any(AbortSignal), "count", "desc", false, false);
  });

  it("saves notes against the pattern without resetting pagination or occurrence counts", async () => {
    list.mockResolvedValue({ ...result, items: [{ ...pattern }] });
    saveNotes.mockResolvedValue("Investigating DNS");
    const store = useDropsStore();
    store.page = 3;
    await store.load();
    expect(await store.saveNotes(pattern, "  Investigating DNS  ")).toBe(true);
    expect(saveNotes).toHaveBeenCalledWith(event.event_id, "  Investigating DNS  ");
    expect(store.items[0]?.notes).toBe("Investigating DNS");
    expect(store.page).toBe(3);
    expect(store.occurrences).toBe(result.summary.total);
    expect(store.notesError).toBeNull();
    expect(store.savingNotes).toBe(false);
  });

  it("preserves saved notes on failure and allows retrying or clearing them", async () => {
    const annotated = { ...pattern, notes: "Prior findings" };
    list.mockResolvedValue({ ...result, items: [{ ...annotated }] });
    saveNotes.mockRejectedValueOnce(new Error("Save failed")).mockResolvedValueOnce("");
    const store = useDropsStore();
    await store.load();
    expect(await store.saveNotes(annotated, "New findings")).toBe(false);
    expect(store.items[0]?.notes).toBe("Prior findings");
    expect(store.notesError).toBe("Save failed");
    expect(store.savingNotes).toBe(false);
    expect(await store.saveNotes(annotated, "")).toBe(true);
    expect(store.items[0]?.notes).toBe("");
    expect(store.notesError).toBeNull();
  });
});

it("renders aggregate counts, ranks, IPv6 and port zero and opens sample details", async () => {
  const wrapper = mount(DropTable, {
    props: {
      items: [pattern], rankOffset: 50, sort: "count", sortDirection: "desc",
      selectedIds: [], disabled: false,
    },
    global: {
      stubs: {
        VTable: { template: "<table><slot /></table>" },
        VChip: { template: "<span><slot /></span>" },
        VBtn: { emits: ["click"], template: "<button @click=\"$emit('click')\">Details</button>" },
        VIcon: true,
      },
    },
  });
  expect(wrapper.text()).toContain("2001:db8::1");
  expect(wrapper.findAll("tbody td")[9]?.text()).toBe("0");
  expect(wrapper.findAll("tbody td")[10]?.text()).toBe("TCP");
  expect(wrapper.findAll("tbody td")[13]?.text()).toBe("No");
  expect(wrapper.text()).toContain("Unavailable");
  expect(wrapper.text()).toContain("1,500");
  expect(wrapper.findAll("tbody td")[1]?.text()).toBe("51");
  expect(wrapper.findAll("tbody td")[3]?.text()).toBe("2026-12-02 18:00:00");
  expect(wrapper.findAll("tbody td")[4]?.text()).toBe("2026-12-01 18:00:00");
  expect(wrapper.text()).not.toContain(".123456789Z");
  await wrapper.get(`button[aria-label="View sample event ${event.event_id}"]`).trigger("click");
  expect(wrapper.emitted("select")?.[0]).toEqual([event]);
  await wrapper.get("thead button").trigger("click");
  expect(wrapper.emitted("sort")?.[0]).toEqual(["count"]);
  await wrapper.get('input[aria-label="Select all patterns on this page"]').setValue(true);
  expect(wrapper.emitted("update:selectedIds")?.[0]).toEqual([[event.event_id]]);
  await wrapper.get(`button[aria-label="Hide pattern ${event.event_id}"]`).trigger("click");
  expect(wrapper.emitted("hide")?.[0]).toEqual([pattern]);
  await wrapper.get(`button[aria-label="Add notes for pattern ${event.event_id}"]`).trigger("click");
  expect(wrapper.emitted("notes")?.[0]).toEqual([pattern]);
  const hidden = { ...pattern, hidden: true, notes: "Investigating DNS", sando_allowed: true };
  await wrapper.setProps({ items: [hidden] });
  expect(wrapper.text()).toContain("Hidden");
  expect(wrapper.findAll("tbody td")[13]?.text()).toBe("Yes");
  await wrapper.get(`button[aria-label="Edit notes for pattern ${event.event_id}"]`).trigger("click");
  expect(wrapper.emitted("notes")?.[1]).toEqual([hidden]);
  await wrapper.get(`button[aria-label="Restore pattern ${event.event_id}"]`).trigger("click");
  expect(wrapper.emitted("restore")?.[0]).toEqual([hidden]);
  await wrapper.setProps({ items: [{
    ...pattern, client_description: "IPv6 client", server_ip: "192.0.2.1",
    server_description: "Destination server",
  }] });
  expect(wrapper.findAll("tbody td")[7]?.text()).toBe("IPv6 client (2001:db8::1)");
  expect(wrapper.findAll("tbody td")[8]?.text()).toBe("Destination server (192.0.2.1)");
  expect(wrapper.findAll("tbody td")[7]?.attributes("title")).toBe("IPv6 client (2001:db8::1)");
  expect(wrapper.findAll("thead th")).toHaveLength(15);
});

it("toggles Sando inclusion independently of manually hidden patterns", async () => {
  list.mockResolvedValue(result);
  const store = useDropsStore();
  store.page = 3;
  store.search = "host";
  await store.applyShowSandoAllowed(true);
  expect(store.page).toBe(1);
  expect(list).toHaveBeenLastCalledWith("host", 50, 0, expect.any(AbortSignal), "count", "desc", false, true);
  await store.applyShowHidden(true);
  expect(list).toHaveBeenLastCalledWith("host", 50, 0, expect.any(AbortSignal), "count", "desc", true, true);
  await store.applyShowSandoAllowed(false);
  expect(list).toHaveBeenLastCalledWith("host", 50, 0, expect.any(AbortSignal), "count", "desc", true, false);
});

it("shows only HH:MM:SS while preserving the timestamp's recorded timezone", () => {
  expect(formatTime(event.timestamp)).toBe("09:00:00");
  expect(formatTime(event.received_at)).toBe("18:00:00");
  expect(formatTime("2026-12-02T00:01:02Z")).toBe("00:01:02");
});
