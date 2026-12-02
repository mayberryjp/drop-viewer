import { expect, test } from "@playwright/test";

test.use({ timezoneId: "America/Los_Angeles" });

const event = {
  event_id: "ea39c6c0-7de7-47cb-b8d7-258978501edf",
  timestamp: "2026-12-02T23:00:00.123456789Z",
  timestamp_local: "2026-12-03T08:00:00.123456789+09:00",
  received_at: "2026-12-03T08:00:00.123456+09:00",
  hostname: "docker-host-01", interface: "veth_app", action: "DROP", direction: "ingress",
  ip_version: 4, source: { ip: "10.0.0.2", port: 42000 },
  destination: { ip: "203.0.113.10", port: 443 }, protocol: 6, tcp_flags: ["SYN"],
  packet_bytes: 60, rule_id: "deny-external-https", policy_generation: 1, reason: "rule-deny",
};
const data = {
  status: "ok", items: [{
    client_ip: event.source.ip, server_ip: event.destination.ip, server_port: 443,
    count: 1234, first_seen: "2026-12-02T08:00:00.123456789+09:00",
    last_seen: event.timestamp_local, sample: event,
  }], total: 1,
  server_time: "2026-12-03T08:01:02.123456+09:00",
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
  await expect(page.getByRole("cell", { name: "2026-12-03 08:00:00", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "2026-12-02 08:00:00", exact: true })).toBeVisible();
  await expect(page.locator("footer")).toContainText("Updated 2026-12-03 08:01:02 (API local)");
  await page.getByRole("button", { name: `View sample event ${event.event_id}` }).click();
  await expect(page.getByRole("dialog").locator(".v-card")).toHaveCSS(
    "background-color", /^rgb\(\d+, \d+, \d+\)$/,
  );
  await expect(page.getByRole("dialog").locator("p").filter({ hasText: "Packet timestamp" })).toHaveText("Packet timestamp (API local): 2026-12-03 08:00:00");
  await expect(page.getByRole("dialog").locator("p").filter({ hasText: "Received" })).toHaveText("Received (container local): 2026-12-03 08:00:00");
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
  await expect(page.getByRole("combobox", { name: "Sort patterns" })).toHaveCount(0);
  await page.getByRole("button", { name: "Last seen", exact: true }).click();
  await expect(page.getByRole("cell", { name: "recent-host veth_app" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "1", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "2", exact: true })).toBeVisible();
  const header = page.getByRole("columnheader").filter({ hasText: "Last seen" });
  await expect(header).toHaveAttribute("aria-sort", "descending");
  const ascending = page.waitForRequest(request => request.url().includes("sort_direction=asc"));
  await page.getByRole("button", { name: "Last seen", exact: true }).click();
  await ascending;
  await expect(header).toHaveAttribute("aria-sort", "ascending");
  await expect(page.locator("tbody")).not.toContainText(".123456789Z");
});

test("confirm single-pattern deletion and reload counts", async ({ page }) => {
  let deleted = false;
  let deleteCalls = 0;
  await page.route("**/v1/firewall/drop-patterns**", route => {
    if (route.request().method() === "DELETE") {
      expect(route.request().postDataJSON()).toEqual({ sample_event_ids: [event.event_id] });
      deleteCalls++;
      deleted = true;
      return route.fulfill({ json: { status: "ok", deleted: 1234 } });
    }
    return route.fulfill({ json: deleted
      ? { ...data, items: [], total: 0, summary: { ...data.summary, total: 0 } }
      : data });
  });
  await page.goto("/");
  await page.getByRole("button", { name: `Delete pattern ${event.event_id}` }).click();
  const dialog = page.getByRole("dialog", { name: "Confirm pattern deletion" });
  await expect(dialog).toContainText("all their underlying logs");
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  expect(deleteCalls).toBe(0);
  await expect(page.getByRole("cell", { name: "1,234", exact: true })).toBeVisible();
  await page.getByRole("button", { name: `Delete pattern ${event.event_id}` }).click();
  await dialog.getByRole("button", { name: "Delete permanently" }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole("heading", { name: "No matching drop patterns" })).toBeVisible();
  await expect(page.locator("footer")).toContainText("0 patterns / 0 occurrences");
  expect(deleteCalls).toBe(1);
});

test("bulk-select patterns and retry failed deletion without losing the selection", async ({ page }) => {
  const secondId = "b9c9fb71-29a1-4ad3-922d-2f925d7f228a";
  let failed = true;
  let deleted = false;
  await page.route("**/v1/firewall/drop-patterns**", route => {
    if (route.request().method() === "DELETE") {
      expect(route.request().postDataJSON()).toEqual({
        sample_event_ids: [event.event_id, secondId],
      });
      if (failed) return route.fulfill({ status: 503, json: { error: "Database unavailable" } });
      deleted = true;
      return route.fulfill({ json: { status: "ok", deleted: 2468 } });
    }
    return route.fulfill({ json: {
      ...data, total: deleted ? 0 : 2,
      items: deleted ? [] : [
        data.items[0],
        { ...data.items[0], client_ip: "10.0.0.3", sample: { ...event, event_id: secondId } },
      ],
      summary: { ...data.summary, total: deleted ? 0 : 2468 },
    } });
  });
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Delete selected (0)" })).toBeDisabled();
  await page.getByRole("checkbox", { name: "Select all patterns on this page" }).check();
  await page.getByRole("button", { name: "Delete selected (2)" }).click();
  const dialog = page.getByRole("dialog", { name: "Confirm pattern deletion" });
  await expect(dialog).toContainText("delete 2 pattern(s)");
  await dialog.getByRole("button", { name: "Delete permanently" }).click();
  await expect(dialog.getByRole("alert")).toContainText("temporarily unavailable");
  await expect(page.getByRole("checkbox", { name: "Select all patterns on this page" })).toBeChecked();
  failed = false;
  await dialog.getByRole("button", { name: "Delete permanently" }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.locator("tbody tr")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Delete selected (0)" })).toBeDisabled();
});
