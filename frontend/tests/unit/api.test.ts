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
