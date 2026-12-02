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
  status: "ok", items: [event], total: 1,
  summary: { total: 1, dropped: 1, would_drop: 0, hosts: 1 },
};

test("view a simple log table, inspect a record and search", async ({ page }) => {
  await page.route("**/v1/firewall/drops?**", route => {
    const search = new URL(route.request().url()).searchParams.get("search");
    return route.fulfill({ json: search ? { ...data, items: [], total: 0, summary: { total: 0, dropped: 0, would_drop: 0, hosts: 0 } } : data });
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Firewall drops", exact: true })).toBeVisible();
  await expect(page.getByRole("combobox")).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Matching event summary" })).toHaveCount(0);
  await expect(page.getByRole("cell", { name: "docker-host-01 veth_app" })).toBeVisible();
  await page.getByRole("button", { name: `View event ${event.event_id}` }).click();
  await expect(page.getByRole("dialog").locator("p").filter({ hasText: "Packet timestamp" })).toContainText(event.timestamp);
  await page.getByRole("button", { name: "Close event details" }).click();
  await page.getByRole("textbox", { name: "Search logs" }).fill("missing-host");
  await page.getByRole("textbox", { name: "Search logs" }).press("Enter");
  await expect(page.getByRole("heading", { name: "No matching firewall drops" })).toBeVisible();
  await page.getByRole("textbox", { name: "Search logs" }).press("Escape");
  await expect(page.getByRole("cell", { name: "docker-host-01 veth_app" })).toBeVisible();
});

test("show API failure and retry successfully", async ({ page }) => {
  let failed = true;
  await page.route("**/v1/firewall/drops?**", route => route.fulfill(
    failed ? { status: 503, json: { error: "Database unavailable" } } : { json: data },
  ));
  await page.goto("/");
  await expect(page.getByRole("alert")).toContainText("temporarily unavailable");
  failed = false;
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByRole("cell", { name: "docker-host-01 veth_app" })).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
});
