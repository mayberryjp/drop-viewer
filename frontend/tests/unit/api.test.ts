import { afterEach, expect, it, vi } from "vitest";

const defaultBackendURL = window.DROP_VIEWER_BACKEND_URL;

afterEach(() => {
  window.DROP_VIEWER_BACKEND_URL = defaultBackendURL;
  vi.resetModules();
});

it.each(["https://api.example.test:8443", "https://api.example.test:8443/"])(
  "sends requests directly to the configured backend %s",
  async backendURL => {
    window.DROP_VIEWER_BACKEND_URL = backendURL;
    const { api } = await import("@/services/api");
    expect(api.getUri({ url: "/firewall/drop-patterns" })).toBe(
      "https://api.example.test:8443/v1/firewall/drop-patterns",
    );

    expect(api.defaults.withCredentials).not.toBe(true);
  },
);

it("requests raw events with explicit pagination and includes hidden patterns", async () => {
  const { api } = await import("@/services/api");
  const get = vi.spyOn(api, "get").mockResolvedValue({ data: { items: [] } });
  try {
    const { listDropEvents } = await import("@/services/drops");
    const signal = new AbortController().signal;
    await listDropEvents("  host  ", 50, 100, signal);
    expect(get).toHaveBeenCalledWith("/firewall/drops", {
      params: {
        search: "host", limit: 50, offset: 100, include_hidden: true,
        include_sando_allowed: false,
      }, signal,
    });

  } finally {
    get.mockRestore();
  }
});

it("sends the Sando inclusion flag for both read APIs", async () => {
  const { api } = await import("@/services/api");
  const get = vi.spyOn(api, "get").mockResolvedValue({ data: { items: [] } });
  try {
    const { listDropEvents, listDrops } = await import("@/services/drops");
    const signal = new AbortController().signal;
    await listDropEvents("", 50, 0, signal, true);
    await listDrops("", 50, 0, signal, "count", "desc", false, true);
    expect(get).toHaveBeenNthCalledWith(1, "/firewall/drops", {
      params: {
        search: undefined, limit: 50, offset: 0,
        include_hidden: true, include_sando_allowed: true,
      }, signal,
    });
    expect(get).toHaveBeenNthCalledWith(2, "/firewall/drop-patterns", {
      params: {
        search: undefined, limit: 50, offset: 0, sort: "count", sort_direction: "desc",
        include_hidden: false, include_sando_allowed: true,
      }, signal,
    });
  } finally {
    get.mockRestore();
  }
});
