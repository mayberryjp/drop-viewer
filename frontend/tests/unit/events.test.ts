import { beforeEach, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { mount } from "@vue/test-utils";
import { useEventsStore } from "@/stores/events";
import { listDropEvents } from "@/services/drops";
import EventTable from "@/components/feature/EventTable.vue";
import type { DropEvent, DropResponse } from "@/types/domain";

vi.mock("@/services/drops", () => ({ listDropEvents: vi.fn() }));
const list = vi.mocked(listDropEvents);
const event: DropEvent = {
  event_id: "ea39c6c0-7de7-47cb-b8d7-258978501edf",
  timestamp: "2026-12-02T09:00:00.123456789Z",
  timestamp_local: "2026-12-02T18:00:00.123456789+09:00",
  received_at: "2026-12-03T18:00:00.123456+09:00",
  hostname: "docker-host-01", interface: "veth_app", action: "DROP", direction: "ingress",
  ip_version: 6, source: { ip: "2001:db8::1", port: 0 },
  destination: { ip: null, port: null }, protocol: 0, tcp_flags: [],
  sando_allowed: false,
  packet_bytes: 0, rule_id: "default", policy_generation: 0, reason: "default-deny",
};
const result: DropResponse = {
  status: "ok", items: [event, { ...event, event_id: "b9c9fb71-29a1-4ad3-922d-2f925d7f228a" }],
  total: 101, server_time: "2026-12-03T18:01:02.123456+09:00",
  summary: { total: 101, dropped: 101, would_drop: 0, hosts: 1 },
};

beforeEach(() => {
  setActivePinia(createPinia());
  list.mockReset();
});

it("shows Sando descriptions and IPs in existing endpoint cells and tooltips", async () => {
  const wrapper = mount(EventTable, {
    props: { items: [{
      ...event,
      source: { ...event.source, local_description: "IPv6 client" },
      destination: { ip: "192.0.2.1", port: 443, local_description: "Server" },
    }] },
    global: {
      stubs: {
        VTable: { template: "<table><slot /></table>" },
        VChip: { template: "<span><slot /></span>" },
        VBtn: { template: "<button><slot /></button>" },
      },
    },
  });
  expect(wrapper.findAll("tbody td")[5]?.text()).toBe("IPv6 client (2001:db8::1)");
  expect(wrapper.findAll("tbody td")[6]?.text()).toBe("Server (192.0.2.1)");
  expect(wrapper.findAll("tbody td")[6]?.attributes("title")).toBe("Server (192.0.2.1)");
  expect(wrapper.findAll("thead th")).toHaveLength(15);
  await wrapper.setProps({ items: [{
    ...event, source: { ...event.source, local_description: " " },
  }] });
  expect(wrapper.findAll("tbody td")[5]?.text()).toBe("2001:db8::1");
  expect(wrapper.findAll("tbody td")[6]?.text()).toBe("Unavailable");
});

it("preserves repeated drops and API arrival order, replacing the snapshot on refresh", async () => {
  list.mockResolvedValue(result);
  const store = useEventsStore();
  await store.load();
  await store.load();
  expect(store.items).toEqual(result.items);
  expect(store.total).toBe(101);
  expect(store.updatedAt).toBe("2026-12-03 18:01:02");
  store.page = 3;
  await store.load();
  expect(list).toHaveBeenLastCalledWith("", 50, 100, expect.any(AbortSignal), false);
  await store.applySearch("host");
  expect(store.page).toBe(1);
  expect(list).toHaveBeenLastCalledWith("host", 50, 0, expect.any(AbortSignal), false);
});

it("retains the last successful snapshot on failure and clears the error on retry", async () => {
  list.mockResolvedValueOnce(result).mockRejectedValueOnce(new Error("Connection failed"))
    .mockResolvedValueOnce({ ...result, items: [], total: 0 });
  const store = useEventsStore();
  await store.load();
  await store.load();
  expect(store.error).toBe("Connection failed");
  expect(store.items).toEqual(result.items);
  expect(store.loading).toBe(false);
  await store.load();
  expect(store.error).toBeNull();
  expect(store.items).toEqual([]);
});

it("ignores superseded and cancelled requests", async () => {
  let resolveOld!: (value: DropResponse) => void;
  list.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
  list.mockResolvedValueOnce({ ...result, items: [], total: 0 });
  const store = useEventsStore();
  const old = store.load();
  const signal = list.mock.calls[0]![3];
  await store.load();
  expect(signal.aborted).toBe(true);
  resolveOld(result);
  await old;
  expect(store.items).toEqual([]);

  list.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
  const cancelled = store.load();
  store.cancel();
  resolveOld(result);
  await cancelled;
  expect(store.items).toEqual([]);
  expect(store.loading).toBe(false);
  expect(store.error).toBeNull();
});

it.each([
  { protocol: 1, name: "ICMP" },
  { protocol: 6, name: "TCP" },
  { protocol: 17, name: "UDP" },
  { protocol: 58, name: "ICMPv6" },
  { protocol: 253, name: "253" },
  { protocol: null, name: "Unknown" },
])("renders protocol $protocol as $name in the live cell and tooltip", ({ protocol, name }) => {
  const wrapper = mount(EventTable, {
    props: { items: [{ ...event, protocol }] },
    global: {
      stubs: {
        VTable: { template: "<table><slot /></table>" },
        VChip: { template: "<span><slot /></span>" },
        VBtn: { template: "<button><slot /></button>" },
      },
    },
  });
  const cell = wrapper.findAll("tbody td")[8]!;
  expect(cell.text()).toBe(name);
  expect(cell.attributes("title")).toBe(name);
});

it("renders every raw row, preserves zero and missing values, and opens full details", async () => {
  const wrapper = mount(EventTable, {
    props: { items: result.items },
    global: {
      stubs: {
        VTable: { template: "<table><slot /></table>" },
        VChip: { template: "<span><slot /></span>" },
        VBtn: { template: "<button><slot /></button>" },
      },
    },
  });
  expect(wrapper.findAll("tbody tr")).toHaveLength(2);
  const cells = wrapper.findAll("tbody tr")[0]!.findAll("td");
  expect(cells[0]!.text()).toBe("2026-12-03 18:00:00");
  expect(wrapper.text()).not.toContain("2026-12-02 18:00:00");
  expect(wrapper.find("thead").text()).not.toContain("Packet time");
  expect(cells[5]!.text()).toBe("2001:db8::1");
  expect(cells[6]!.text()).toBe("Unavailable");
  expect(cells[7]!.text()).toBe("-");
  expect(cells[8]!.text()).toBe("0");
  expect(cells[10]!.text()).toBe("0");
  expect(cells[13]!.text()).toBe("No");
  expect(cells[14]!.text()).toBe("Details");
  expect(wrapper.find("thead").text()).not.toContain("Source port");
  expect(wrapper.find("thead").text()).not.toContain("IP version");
  expect(wrapper.find("thead").text()).not.toContain("Policy generation");
  expect(wrapper.find("thead").text()).not.toContain("Event ID");
  expect(wrapper.text()).not.toContain(event.event_id);
  await wrapper.get(`button[aria-label="View event ${event.event_id}"]`).trigger("click");
  expect(wrapper.emitted("select")?.[0]).toEqual([event]);
  await wrapper.setProps({ items: [{ ...event, destination: { ...event.destination, port: 0 } }] });
  expect(wrapper.findAll("tbody td")[7]!.text()).toBe("0");
  await wrapper.setProps({ items: [{ ...event, sando_allowed: true }] });
  expect(wrapper.findAll("tbody td")[13]!.text()).toBe("Yes");
});

it("includes Sando allowed only when requested and resets pagination", async () => {
  list.mockResolvedValue(result);
  const store = useEventsStore();
  store.page = 3;
  store.search = "host";
  await store.applyShowSandoAllowed(true);
  expect(store.page).toBe(1);
  expect(list).toHaveBeenLastCalledWith("host", 50, 0, expect.any(AbortSignal), true);
  await store.applyShowSandoAllowed(false);
  expect(list).toHaveBeenLastCalledWith("host", 50, 0, expect.any(AbortSignal), false);
});
