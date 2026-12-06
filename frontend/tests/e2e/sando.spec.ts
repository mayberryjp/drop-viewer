import { expect, test } from "@playwright/test";

test.use({ timezoneId: "America/Los_Angeles" });

const status = {
  status: "ok",
  refresh_interval_seconds: 60,
  reclassifying: false,
  reclassification_error: null,
  server_time: "2026-12-06T10:01:00+09:00",
  items: [
    {
      url: "http://sando-one.test:8044", last_sync: "2026-12-06T10:01:00+09:00",
      last_attempt: "2026-12-06T10:01:00+09:00", entry_count: 373, cached: true, error: null,
    },
    {
      url: "http://sando-two.test:8044", last_sync: "2026-12-06T09:59:00+09:00",
      last_attempt: "2026-12-06T10:01:00+09:00", entry_count: 24, cached: true, error: "HTTP 503",
    },
  ],
};

test("shows per-endpoint sync times and counts, polls every minute, and stops on navigation", async ({ page }) => {
  let requests = 0;
  await page.clock.install({ time: new Date("2026-12-06T01:00:00Z") });
  await page.clock.pauseAt(new Date("2026-12-06T01:00:01Z"));
  await page.route("**/v1/sando/status", route => {
    requests++;
    return route.fulfill({ json: status });
  });
  await page.route("**/v1/firewall/drops?**", route => route.fulfill({
    json: { status: "ok", items: [], total: 0, server_time: status.server_time },
  }));
  await page.goto("/sando");
  await expect(page.getByRole("tab", { name: "Sando imports", exact: true })).toHaveAttribute("aria-selected", "true");
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0).locator("td").nth(0)).toHaveText(status.items[0]!.url);
  await expect(rows.nth(0).locator("td").nth(1)).toHaveText("2026-12-06 10:01:00");
  await expect(rows.nth(0).locator("td").nth(2)).toHaveText("373");
  await expect(rows.nth(0)).toContainText("Synced");
  await expect(rows.nth(1)).toContainText("Failed (using cached list)");
  await expect(rows.nth(1)).toContainText("HTTP 503");
  await expect(rows.nth(1).locator("td").nth(1)).toHaveText("2026-12-06 09:59:00");
  await expect(rows.nth(1).locator("td").nth(2)).toHaveText("24");
  await page.clock.runFor(59999);
  expect(requests).toBe(1);
  await page.clock.runFor(1);
  await expect.poll(() => requests).toBe(2);
  await expect(page.getByRole("button", { name: "Refresh", exact: true })).not.toHaveClass(/v-btn--loading/);
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect.poll(() => requests).toBe(3);
  await page.getByRole("tab", { name: "Live drops", exact: true }).click();
  await expect(page).toHaveURL(/\/live$/);
  await page.clock.runFor(60000);
  expect(requests).toBe(3);
});

test("keeps stale status on API failure and supports retry and an unconfigured backend", async ({ page }) => {
  let failed = false;
  let empty = false;
  await page.route("**/v1/sando/status", route => route.fulfill(failed
    ? { status: 503, json: { error: "Database unavailable" } }
    : { json: { ...status, items: empty ? [] : status.items } }));
  await page.goto("/sando");
  await expect(page.locator("tbody tr")).toHaveCount(2);
  failed = true;
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("temporarily unavailable");
  await expect(page.getByText("Showing the last successful result; data may be stale.")).toBeVisible();
  await expect(page.locator("tbody tr")).toHaveCount(2);
  failed = false;
  empty = true;
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(page.getByText("No Sando endpoints configured. Set SANDO_URLS on the backend.")).toBeVisible();
});

test("shows history reclassification progress and failures separately from endpoint imports", async ({ page }) => {
  let failure = false;
  await page.route("**/v1/sando/status", route => route.fulfill({
    json: {
      ...status, reclassifying: !failure,
      reclassification_error: failure ? "Database unavailable" : null,
    },
  }));
  await page.goto("/sando");
  await expect(page.getByText("Reclassifying stored drops in batches. New drops use the latest cached lists.")).toBeVisible();
  failure = true;
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Historical drop classification failed");
  await expect(page.getByRole("alert")).toContainText("history will retry");
});

test("shows independent localhost import status without adding columns", async ({ page }) => {
  await page.route("**/v1/sando/status", route => route.fulfill({
    json: {
      ...status,
      items: [{
        ...status.items[0],
        localhosts: {
          url: status.items[0]!.url,
          last_sync: "2026-12-06T09:59:00+09:00",
          last_attempt: "2026-12-06T10:01:00+09:00",
          entry_count: 42, cached: true, error: "Hosts HTTP 503",
        },
      }],
    },
  }));
  await page.goto("/sando");
  await expect(page.locator("thead th")).toHaveCount(5);
  const row = page.locator("tbody tr");
  await expect(row.locator("td").nth(1)).toContainText("Hosts: 2026-12-06 09:59:00");
  await expect(row.locator("td").nth(2)).toContainText("Hosts: 42");
  await expect(row.locator("td").nth(3)).toContainText("Hosts: 2026-12-06 10:01:00");
  await expect(row).toContainText("Hosts: Failed (using cached list)");
  await expect(row).toContainText("Hosts HTTP 503");
});
