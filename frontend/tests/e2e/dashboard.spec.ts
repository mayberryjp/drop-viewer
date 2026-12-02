import { expect, test } from "@playwright/test";

const event = {
  event_id: "ea39c6c0-7de7-47cb-b8d7-258978501edf",
  timestamp: "2026-12-02T09:00:00.123456789Z",
  received_at: "2026-12-02T18:00:00.123456+09:00",
  hostname: "docker-host-01", interface: "veth_app", action: "DROP", direction: "ingress",
  ip_version: 4, source: { ip: "10.0.0.2", port: 42000 },
  destination: { ip: "203.0.113.10", port: 443 }, protocol: 6, tcp_flags: ["SYN"],
  packet_bytes: 60, rule_id: "deny-external-https", policy_generation: 1, reason: "rule-deny",
};
const data = {
  status: "ok", items: [{
    client_ip: event.source.ip, server_ip: event.destination.ip, server_port: 443,
    count: 1234, first_seen: event.timestamp, last_seen: event.timestamp, sample: event,
  }], total: 1,
  summary: { total: 1234, dropped: 1234, would_drop: 0, hosts: 1 },
};

test("view ranked patterns, inspect a sample and search", async ({ page }) => {
  await page.route("**/v1/firewall/drop-patterns?**", route => {
    const search = new URL(route.request().url()).searchParams.get("search");
    return route.fulfill({ json: search ? { ...data, items: [], total: 0, summary: { total: 0, dropped: 0, would_drop: 0, hosts: 0 } } : data });
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Firewall drop patterns", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "1,234", exact: true })).toBeVisible();
  await expect(page.locator("footer")).toContainText("1 patterns / 1,234 occurrences");
  await expect(page.getByRole("cell", { name: "docker-host-01 veth_app" })).toBeVisible();
  await page.getByRole("button", { name: `View sample event ${event.event_id}` }).click();
  await expect(page.getByRole("dialog").locator(".v-card")).toHaveCSS(
    "background-color", /^rgb\(\d+, \d+, \d+\)$/,
  );
  await expect(page.getByRole("dialog").locator("p").filter({ hasText: "Packet timestamp" })).toContainText(event.timestamp);
  await page.getByRole("button", { name: "Close event details" }).click();
  await page.getByRole("textbox", { name: "Search patterns" }).fill("missing-host");
  await page.getByRole("textbox", { name: "Search patterns" }).press("Enter");
  await expect(page.getByRole("heading", { name: "No matching drop patterns" })).toBeVisible();
  await page.getByRole("textbox", { name: "Search patterns" }).press("Escape");
  await expect(page.getByRole("cell", { name: "docker-host-01 veth_app" })).toBeVisible();
});

test("show API failure and retry successfully", async ({ page }) => {
  let failed = true;
  await page.route("**/v1/firewall/drop-patterns?**", route => route.fulfill(
    failed ? { status: 503, json: { error: "Database unavailable" } } : { json: data },
  ));
  await page.goto("/");
  await expect(page.getByRole("alert")).toContainText("temporarily unavailable");
  failed = false;
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByRole("cell", { name: "docker-host-01 veth_app" })).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("switch sorting and paginate ranked patterns on the server", async ({ page }) => {
  await page.route("**/v1/firewall/drop-patterns?**", route => {
    const params = new URL(route.request().url()).searchParams;
    const recent = params.get("sort") === "last_seen";
    const secondPage = params.get("offset") === "50";
    const item = data.items[0]!;
    return route.fulfill({ json: {
      ...data, total: 51,
      items: [{
        ...item, count: recent ? 2 : 1234,
        sample: { ...event, hostname: secondPage ? "page-two" : recent ? "recent-host" : event.hostname },
      }],
    } });
  });
  await page.goto("/");
  await expect(page.getByRole("cell", { name: "docker-host-01 veth_app" })).toBeVisible();
  await page.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(page.getByRole("cell", { name: "page-two veth_app" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "51", exact: true })).toBeVisible();
  await page.getByRole("combobox", { name: "Sort patterns" }).press("ArrowDown");
  await page.getByRole("option", { name: "Most recently seen" }).click();
  await expect(page.getByRole("cell", { name: "recent-host veth_app" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "1", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "2", exact: true })).toBeVisible();
});
