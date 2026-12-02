import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { mount } from "@vue/test-utils";
import { useDropsStore } from "@/stores/drops";
import { listDrops } from "@/services/drops";
import DropTable from "@/components/feature/DropTable.vue";
import type { DropEvent, DropResponse } from "@/types/domain";

vi.mock("@/services/drops", () => ({ listDrops: vi.fn() }));
const list = vi.mocked(listDrops);
const event: DropEvent = {
  event_id: "ea39c6c0-7de7-47cb-b8d7-258978501edf",
  timestamp: "2026-12-02T09:00:00.123456789Z",
  received_at: "2026-12-02T18:00:00.123456+09:00",
  hostname: "docker-host-01",
  interface: "veth_app",
  action: "DROP",
  direction: "ingress",
  ip_version: 6,
  source: { ip: "2001:db8::1", port: 0 },
  destination: { ip: null, port: null },
  protocol: 6,
  tcp_flags: ["SYN"],
  packet_bytes: 60,
  rule_id: "default",
  policy_generation: 1,
  reason: "default-deny",
};
const result: DropResponse = {
  status: "ok", items: [event], total: 101,
  summary: { total: 101, dropped: 100, would_drop: 1, hosts: 2 },
};

beforeEach(() => {
  setActivePinia(createPinia());
  list.mockReset();
});

describe("drop store", () => {
  it("requests explicit pagination and resets search to page one", async () => {
    list.mockResolvedValue(result);
    const store = useDropsStore();
    store.page = 3;
    await store.load();
    expect(list).toHaveBeenLastCalledWith(store.search, 50, 100, expect.any(AbortSignal));
    await store.applySearch("host");
    expect(store.page).toBe(1);
    expect(store.items).toEqual([event]);
    expect(store.total).toBe(101);
    expect(store.loading).toBe(false);
  });

  it("shows a failure without silently replacing last successful data", async () => {
    list.mockResolvedValueOnce(result).mockRejectedValueOnce(new Error("Connection failed"));
    const store = useDropsStore();
    await store.load();
    await store.load();
    expect(store.error).toBe("Connection failed");
    expect(store.items).toEqual([event]);
    expect(store.loading).toBe(false);
  });

  it("does not allow a stale request to overwrite newer results", async () => {
    let resolveOld: ((value: DropResponse) => void) | undefined;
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
});

it("renders IPv6, port zero, nullable endpoints and emits the selected event", async () => {
  const wrapper = mount(DropTable, {
    props: { items: [event] },
    global: {
      stubs: {
        VTable: { template: "<table><slot /></table>" },
        VChip: { template: "<span><slot /></span>" },
        VBtn: { template: "<button @click=\"$emit('click')\">Details</button>" },
      },
    },
  });
  expect(wrapper.text()).toContain("2001:db8::1");
  expect(wrapper.text()).toContain("port 0");
  expect(wrapper.text()).toContain("Unavailable");
  expect(wrapper.text()).toContain("+09:00");
  await wrapper.get("button").trigger("click");
  expect(wrapper.emitted("select")?.[0]).toEqual([event]);
});
