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
  sando_allowed: false,
  packet_bytes: 60, rule_id: "deny-external-https", policy_generation: 1, reason: "rule-deny",
};
const data = {
  status: "ok", items: [{
    hidden: false,
    sando_allowed: false,
    notes: "",
    client_ip: event.source.ip, server_ip: event.destination.ip, server_port: 443,
    count: 1234, first_seen: "2026-12-02T08:00:00.123456789+09:00",
    last_seen: event.timestamp_local, sample: event,
  }], total: 1,
  server_time: "2026-12-03T08:01:02.123456+09:00",
  summary: { total: 1234, dropped: 1234, would_drop: 0, hosts: 1 },
};

for (const view of [
  { path: "/live", endpoint: "drops", patterns: false },
  { path: "/", endpoint: "drop-patterns", patterns: true },
]) {
  test(`${view.endpoint} hides Sando allowed by default and exposes its column when enabled`, async ({ page }) => {
    const approvedEvent = { ...event, sando_allowed: true };
    const approvedPattern = { ...data.items[0]!, sando_allowed: true, sample: approvedEvent };
    await page.route(`**/v1/firewall/${view.endpoint}?**`, route => {
      const params = new URL(route.request().url()).searchParams;
      const include = params.get("include_sando_allowed") === "true";
      return route.fulfill({
        json: {
          ...data, items: include ? [view.patterns ? approvedPattern : approvedEvent] : [],
          total: include ? 1 : 0,
          summary: { total: include ? 1 : 0, dropped: include ? 1 : 0, would_drop: 0, hosts: include ? 1 : 0 },
        },
      });
    });
    await page.goto(view.path);
    const checkbox = page.getByRole("checkbox", { name: "Show Sando allowed", exact: true });
    await expect(checkbox).not.toBeChecked();
    await expect(page.getByRole("heading", { name: view.patterns ? "No matching drop patterns" : "No matching drops", exact: true })).toBeVisible();
    await checkbox.check();
    await expect(page.locator("tbody tr")).toHaveCount(1);
    await expect(page.getByRole("columnheader", { name: "Sando allowed", exact: true })).toBeVisible();
    await expect(page.locator("tbody td").nth(13)).toHaveText("Yes");
    await checkbox.uncheck();
    await expect(page.locator("tbody tr")).toHaveCount(0);
  });
}

test("live tab shows repeated raw events, newest arrivals first, with structured data and details", async ({ page }) => {
  const newer = { ...event, event_id: "b9c9fb71-29a1-4ad3-922d-2f925d7f228a",
    received_at: "2026-12-03T08:00:01.123456+09:00" };
  await page.route("**/v1/firewall/drop-patterns?**", route => route.fulfill({ json: data }));
  await page.route("**/v1/firewall/drops?**", route => {
    const params = new URL(route.request().url()).searchParams;
    expect(params.get("include_hidden")).toBe("true");
    expect(params.get("limit")).toBe("50");
    expect(params.get("offset")).toBe("0");
    return route.fulfill({ json: { ...data, items: [newer, event], total: 2 } });
  });
  await page.goto("/");
  await page.getByRole("tab", { name: "Live drops", exact: true }).click();
  await expect(page).toHaveURL(/\/live$/);
  await expect(page.getByRole("tab", { name: "Live drops", exact: true })).toHaveAttribute("aria-selected", "true");
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0).getByRole("button", { name: `View event ${newer.event_id}`, exact: true })).toHaveCount(1);
  await expect(rows.nth(1).getByRole("button", { name: `View event ${event.event_id}`, exact: true })).toHaveCount(1);
  await expect(page.getByRole("columnheader", { name: "Policy generation", exact: true })).toHaveCount(0);
  await expect(page.getByRole("columnheader", { name: "Event ID", exact: true })).toHaveCount(0);
  await expect(page.getByRole("columnheader", { name: "Packet time (API local)", exact: true })).toHaveCount(0);
  await expect(rows.nth(0).getByRole("cell", { name: "2026-12-03 08:00:01", exact: true })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "Source port", exact: true })).toHaveCount(0);
  await expect(page.getByRole("columnheader", { name: "IP version", exact: true })).toHaveCount(0);
  await expect(page.getByRole("columnheader", { name: "Dest port", exact: true })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "Protocol", exact: true })).toBeVisible();
  await expect(rows.nth(0).getByRole("cell", { name: "42000", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: `View event ${newer.event_id}`, exact: true }).click();
  await expect(page.getByRole("dialog").locator("pre")).toContainText(newer.event_id);
  await expect(page.getByRole("dialog").locator("pre")).toContainText('"policy_generation": 1');
  await expect(page.getByRole("dialog").locator("pre")).toContainText(newer.timestamp_local);
  await expect(page.getByRole("dialog").locator("pre")).toContainText('"ip_version": 4');
  await expect(page.getByRole("dialog").locator("pre")).toContainText('"port": 42000');
  await page.getByRole("button", { name: "Close event details" }).click();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Live firewall drops", exact: true })).toBeVisible();
  await expect(rows).toHaveCount(2);
  await page.getByRole("tab", { name: "Patterns", exact: true }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("cell", { name: "1,234", exact: true })).toBeVisible();
});

test("live table keeps columns on one line and uses page scrolling instead of inner scrollbars", async ({ page }) => {
  const items = Array.from({ length: 20 }, (_, index) => ({
    ...event,
    event_id: `00000000-0000-4000-8000-${String(index).padStart(12, "0")}`,
    hostname: "a-long-container-hostname-for-layout-testing",
    action: "WOULD_DROP", ip_version: 6,
    source: { ip: "2001:db8:1234:5678:abcd:ef01:2345:6789", port: 42000 },
    rule_id: "a-long-unbroken-firewall-rule-name-that-must-remain-readable",
  }));
  await page.route("**/v1/firewall/drops?**", route => route.fulfill({
    json: { ...data, items, total: items.length },
  }));
  await page.goto("/live");
  await expect(page.locator("tbody tr")).toHaveCount(items.length);
  await expect(page.locator("tbody tr").first().locator("td").nth(1)).toHaveAttribute("title", items[0]!.hostname);
  await expect(page.locator("tbody tr").first().locator("td").nth(11)).toHaveAttribute("title", items[0]!.rule_id);
  await page.getByRole("button", { name: "Pause live", exact: true }).click();
  for (const width of [1440, 1024, 768, 360]) {
    await page.setViewportSize({ width, height: 720 });
    const cells = await page.locator(".live-events-table th, .live-events-table td").evaluateAll(elements =>
      elements.map(element => getComputedStyle(element).whiteSpace),
    );
    expect(cells.every(value => value === "nowrap"), `single-line columns at ${width}px`).toBe(true);
    const sizes = await page.locator(".live-events-table .v-table__wrapper").evaluate(element => ({
      width: element.clientWidth, scrollWidth: element.scrollWidth,
      height: element.clientHeight, scrollHeight: element.scrollHeight,
      pageWidth: document.documentElement.clientWidth,
      pageScrollWidth: document.documentElement.scrollWidth,
      pageHeight: document.documentElement.clientHeight,
      pageScrollHeight: document.documentElement.scrollHeight,
    }));
    expect(sizes.scrollWidth, `table horizontal overflow at ${width}px`).toBeLessThanOrEqual(sizes.width);
    expect(sizes.scrollHeight, `table vertical overflow at ${width}px`).toBeLessThanOrEqual(sizes.height);
    expect(sizes.pageScrollWidth, `page horizontal overflow at ${width}px`).toBeLessThanOrEqual(sizes.pageWidth);
    expect(sizes.pageScrollHeight).toBeGreaterThan(sizes.pageHeight);
  }
  await page.locator("tbody tr").last().getByRole("button").click();
  await expect(page.getByRole("dialog").locator("pre")).toContainText(items[19]!.rule_id);
});

for (const path of ["/", "/live", "/sando"]) {
  test(`${path} uses the page width without a boxed or internally scrolling table`, async ({ page }) => {
    await page.route("**/v1/firewall/drop-patterns?**", route => route.fulfill({ json: data }));
    await page.route("**/v1/firewall/drops?**", route => route.fulfill({
      json: { ...data, items: [event] },
    }));
    await page.route("**/v1/sando/status", route => route.fulfill({
      json: {
        status: "ok", refresh_interval_seconds: 60, reclassifying: false,
        reclassification_error: null, server_time: data.server_time,
        items: [{
          url: "http://a-long-sando-endpoint-for-layout-testing.example.test:8044",
          last_sync: data.server_time, last_attempt: data.server_time,
          entry_count: 373, error: null, cached: true,
        }],
      },
    }));
    await page.goto(path);
    const table = page.locator("table");
    await expect(table).toBeVisible();
    expect(await table.evaluate(element => element.closest(".v-card") !== null)).toBe(false);
    for (const width of [1920, 1440, 360]) {
      await page.setViewportSize({ width, height: 720 });
      await page.evaluate(() => window.scrollTo(0, 0));
      const layout = await page.locator(".v-table__wrapper").evaluate(element => ({
        overflowX: getComputedStyle(element).overflowX,
        overflowY: getComputedStyle(element).overflowY,
        shellWidth: element.closest(".app-shell")!.getBoundingClientRect().width,
        viewportWidth: document.documentElement.clientWidth,
        tableRight: element.querySelector("table")!.getBoundingClientRect().right,
      }));
      expect(layout.overflowX).toBe("visible");
      expect(layout.overflowY).toBe("visible");
      expect(layout.shellWidth).toBeCloseTo(layout.viewportWidth, 0);
      if (layout.tableRight > layout.viewportWidth) {
        await page.evaluate(() => window.scrollTo(document.documentElement.scrollWidth, 0));
        expect(await page.evaluate(() => window.scrollX)).toBeGreaterThan(0);
        const lastColumn = await page.locator("thead th").last().boundingBox();
        expect(lastColumn!.x).toBeGreaterThanOrEqual(0);
        expect(lastColumn!.x + lastColumn!.width).toBeLessThanOrEqual(layout.viewportWidth + 1);
      }
    }
  });
}

test("live polling updates every two seconds, supports pause and history, and stops on navigation", async ({ page }) => {
  let requests = 0;
  await page.clock.install({ time: new Date("2026-12-03T00:00:00Z") });
  await page.clock.pauseAt(new Date("2026-12-03T00:00:01Z"));
  await page.route("**/v1/firewall/drop-patterns?**", route => route.fulfill({ json: data }));
  await page.route("**/v1/firewall/drops?**", route => {
    requests++;
    const params = new URL(route.request().url()).searchParams;
    const secondPage = params.get("offset") === "50";
    return route.fulfill({ json: { ...data, total: 51, items: [{
      ...event, hostname: secondPage ? "history-host" : `live-host-${requests}`,
    }] } });
  });
  await page.goto("/live");
  await expect(page.getByRole("cell", { name: "live-host-1", exact: true })).toBeVisible();
  await page.clock.runFor(1999);
  expect(requests).toBe(1);
  await page.clock.runFor(1);
  await expect(page.getByRole("cell", { name: "live-host-2", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Pause live", exact: true }).click();
  await page.clock.runFor(4000);
  expect(requests).toBe(2);
  await page.getByRole("button", { name: "Resume live", exact: true }).click();
  await expect(page.getByRole("cell", { name: "live-host-3", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(page.getByRole("cell", { name: "history-host", exact: true })).toBeVisible();
  await page.clock.runFor(4000);
  expect(requests).toBe(4);
  await page.getByRole("textbox", { name: "Search drops" }).fill("host");
  await page.getByRole("textbox", { name: "Search drops" }).press("Enter");
  await expect(page.getByRole("cell", { name: "live-host-5", exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Patterns", exact: true }).click();
  await page.clock.runFor(1);
  await expect(page.getByRole("heading", { name: "Firewall drop patterns", exact: true })).toBeVisible();
  await page.clock.runFor(4000);
  expect(requests).toBe(5);
});

test("live view exposes stale data and retry errors, and search can show an empty result", async ({ page }) => {
  let failed = false;
  await page.route("**/v1/firewall/drops?**", route => {
    const search = new URL(route.request().url()).searchParams.get("search");
    return route.fulfill(failed ? { status: 503, json: { error: "Database unavailable" } } : {
      json: { ...data, items: search ? [] : [event], total: search ? 0 : 1 },
    });
  });
  await page.goto("/live");
  await expect(page.getByRole("cell", { name: "docker-host-01", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Pause live", exact: true }).click();
  failed = true;
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("temporarily unavailable");
  await expect(page.getByText("Showing the last successful result; data may be stale.")).toBeVisible();
  await expect(page.locator("tbody tr")).toHaveCount(1);
  failed = false;
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.getByRole("textbox", { name: "Search drops" }).fill("missing-host");
  await page.getByRole("textbox", { name: "Search drops" }).press("Enter");
  await expect(page.getByRole("heading", { name: "No matching drops", exact: true })).toBeVisible();
  await page.getByRole("textbox", { name: "Search drops" }).press("Escape");
  await expect(page.locator("tbody tr")).toHaveCount(1);
});

test("calls the runtime-configured backend directly from the browser", async ({ page }) => {
  await page.route("**/config.js", route => route.fulfill({
    contentType: "application/javascript",
    body: 'window.DROP_VIEWER_BACKEND_URL = "https://api.example.test:8443";',
  }));
  await page.route("https://api.example.test:8443/v1/firewall/drop-patterns?**", route =>
    route.fulfill({ json: data }),
  );
  const request = page.waitForRequest(
    request => request.url().startsWith("https://api.example.test:8443/v1/"),
  );
  await page.goto("/");
  expect(new URL((await request).url()).origin).not.toBe(new URL(page.url()).origin);
  await expect(page.getByRole("cell", { name: "1,234", exact: true })).toBeVisible();
});

test("auto-refresh waits a full minute and manual refresh remains available", async ({ page }) => {
  let requests = 0;
  await page.clock.install({ time: new Date("2026-12-03T00:00:00Z") });
  await page.clock.pauseAt(new Date("2026-12-03T00:00:01Z"));
  await page.route("**/v1/firewall/drop-patterns?**", route => {
    requests++;
    return route.fulfill({ json: data });
  });
  await page.goto("/");
  await expect(page.getByRole("cell", { name: "1,234", exact: true })).toBeVisible();
  expect(requests).toBe(1);
  await page.clock.runFor(59999);
  expect(requests).toBe(1);
  await page.clock.runFor(1);
  await expect.poll(() => requests).toBe(2);
  const refresh = page.getByRole("button", { name: "Refresh", exact: true });
  await expect(refresh).not.toHaveClass(/v-btn--loading/);
  await refresh.click();
  await expect.poll(() => requests).toBe(3);
});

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

test("hide a pattern, show hidden patterns, restore it, and toggle back", async ({ page }) => {
  let hidden = false;
  let visibilityCalls = 0;
  await page.route("**/v1/firewall/drop-patterns**", route => {
    expect(route.request().method()).not.toBe("DELETE");
    if (route.request().method() === "PATCH") {
      const body = route.request().postDataJSON();
      expect(body).toEqual({ sample_event_ids: [event.event_id], hidden: !hidden });
      visibilityCalls++;
      hidden = body.hidden;
      return route.fulfill({ json: { status: "ok", updated: 1 } });
    }
    const showHidden = new URL(route.request().url()).searchParams.get("include_hidden") === "true";
    return route.fulfill({ json: hidden && !showHidden
      ? { ...data, items: [], total: 0, summary: { ...data.summary, total: 0 } }
      : { ...data, items: [{ ...data.items[0], hidden }] } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: `Hide pattern ${event.event_id}` }).click();
  const dialog = page.getByRole("dialog", { name: "Confirm hiding patterns" });
  await expect(dialog.locator(".v-card")).toHaveCSS(
    "background-color", /^rgb\(\d+, \d+, \d+\)$/,
  );
  await expect(dialog).toContainText("All underlying logs are kept");
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  expect(visibilityCalls).toBe(0);
  await expect(page.getByRole("cell", { name: "1,234", exact: true })).toBeVisible();
  await page.getByRole("button", { name: `Hide pattern ${event.event_id}` }).click();
  await dialog.getByRole("button", { name: "Hide patterns", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole("heading", { name: "No matching drop patterns" })).toBeVisible();
  await expect(page.locator("footer")).toContainText("0 patterns / 0 occurrences");
  expect(visibilityCalls).toBe(1);
  await page.getByRole("checkbox", { name: "Show hidden", exact: true }).check();
  await expect(page.locator("tbody")).toContainText("Hidden");
  await expect(page.getByRole("cell", { name: "1,234", exact: true })).toBeVisible();
  await page.getByRole("checkbox", { name: "Show hidden", exact: true }).uncheck();
  await expect(page.locator("tbody tr")).toHaveCount(0);
  await page.getByRole("checkbox", { name: "Show hidden", exact: true }).check();
  await page.getByRole("button", { name: `Restore pattern ${event.event_id}` }).click();
  await expect(page.getByRole("button", { name: `Hide pattern ${event.event_id}` })).toBeVisible();
  await expect(page.locator("tbody")).not.toContainText("Hidden");
  await page.getByRole("checkbox", { name: "Show hidden", exact: true }).uncheck();
  await expect(page.getByRole("cell", { name: "1,234", exact: true })).toBeVisible();
  expect(visibilityCalls).toBe(2);
});

test("close the hide confirmation before a slow table reload finishes", async ({ page }) => {
  let hidden = false;
  let visibilityCalls = 0;
  let releaseReload!: () => void;
  const reload = new Promise<void>(resolve => { releaseReload = resolve; });
  await page.route("**/v1/firewall/drop-patterns**", async route => {
    if (route.request().method() === "PATCH") {
      expect(route.request().postDataJSON()).toEqual({
        sample_event_ids: [event.event_id], hidden: true,
      });
      visibilityCalls++;
      hidden = true;
      return route.fulfill({ json: { status: "ok", updated: 1 } });
    }
    if (hidden) await reload;
    return route.fulfill({ json: hidden
      ? { ...data, items: [], total: 0, summary: { ...data.summary, total: 0 } }
      : data });
  });
  await page.goto("/");
  await page.getByRole("checkbox", { name: `Select pattern ${event.event_id}` }).check();
  await page.getByRole("button", { name: "Hide selected (1)", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Confirm hiding patterns" });
  await dialog.getByRole("button", { name: "Hide patterns", exact: true }).click();
  try {
    await expect(dialog).not.toBeVisible();
    await expect(page.getByLabel("Loading firewall drops")).toBeVisible();
    await expect(page.getByRole("button", { name: "Hide selected (0)", exact: true })).toBeDisabled();
    expect(visibilityCalls).toBe(1);
  } finally {
    releaseReload();
  }
  await expect(page.getByRole("heading", { name: "No matching drop patterns" })).toBeVisible();
});

test("bulk-select patterns and retry failed hiding without losing the selection", async ({ page }) => {
  const secondId = "b9c9fb71-29a1-4ad3-922d-2f925d7f228a";
  let failed = true;
  let hidden = false;
  await page.route("**/v1/firewall/drop-patterns**", route => {
    if (route.request().method() === "PATCH") {
      expect(route.request().postDataJSON()).toEqual({
        sample_event_ids: [event.event_id, secondId], hidden: true,
      });
      if (failed) return route.fulfill({ status: 503, json: { error: "Database unavailable" } });
      hidden = true;
      return route.fulfill({ json: { status: "ok", updated: 2 } });
    }
    return route.fulfill({ json: {
      ...data, total: hidden ? 0 : 2,
      items: hidden ? [] : [
        data.items[0],
        { ...data.items[0], client_ip: "10.0.0.3", sample: { ...event, event_id: secondId } },
      ],
      summary: { ...data.summary, total: hidden ? 0 : 2468 },
    } });
  });
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Hide selected (0)" })).toBeDisabled();
  await page.getByRole("checkbox", { name: "Select all patterns on this page" }).check();
  await page.getByRole("button", { name: "Hide selected (2)" }).click();
  const dialog = page.getByRole("dialog", { name: "Confirm hiding patterns" });
  await expect(dialog).toContainText("Hide 2 pattern(s)");
  await dialog.getByRole("button", { name: "Hide patterns", exact: true }).click();
  await expect(dialog.getByRole("alert")).toContainText("temporarily unavailable");
  await expect(page.getByRole("checkbox", { name: "Select all patterns on this page" })).toBeChecked();
  failed = false;
  await dialog.getByRole("button", { name: "Hide patterns", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.locator("tbody tr")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Hide selected (0)" })).toBeDisabled();
});

test("edit investigation notes in an opaque popup, cancel, persist, and clear", async ({ page }) => {
  let notes = "";
  let saves = 0;
  await page.route("**/v1/firewall/drop-patterns**", route => {
    if (route.request().method() === "PUT") {
      expect(new URL(route.request().url()).pathname).toBe("/v1/firewall/drop-patterns/notes");
      const body = route.request().postDataJSON();
      expect(body.sample_event_id).toBe(event.event_id);
      notes = body.notes.trim();
      saves++;
      return route.fulfill({ json: { status: "ok", notes } });
    }
    return route.fulfill({ json: { ...data, items: [{ ...data.items[0], notes }] } });
  });
  await page.goto("/");
  await expect(page.getByRole("columnheader", { name: "Notes", exact: true })).toBeVisible();
  const add = page.getByRole("button", { name: `Add notes for pattern ${event.event_id}` });
  const edit = page.getByRole("button", { name: `Edit notes for pattern ${event.event_id}` });
  const dialog = page.getByRole("dialog", { name: "Edit investigation notes" });
  await expect(add).toHaveText("No");
  await add.click();
  await expect(dialog.locator(".v-card")).toHaveCSS(
    "background-color", /^rgb\(\d+, \d+, \d+\)$/,
  );
  const input = dialog.getByRole("textbox", { name: "Investigation notes" });
  await input.fill("Unsaved investigation");
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  expect(saves).toBe(0);
  await add.click();
  await expect(input).toHaveValue("");
  const findings = "Checked the service.\nNext: investigate the firewall rule.\n<script>plain text</script>";
  await input.fill(findings);
  await dialog.getByRole("button", { name: "Save notes", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(edit).toHaveText("Yes");
  await expect(page.locator("footer")).toContainText("1 patterns / 1,234 occurrences");
  await page.reload();
  await edit.click();
  await expect(input).toHaveValue(findings);
  await input.fill("Revised investigation");
  await dialog.getByRole("button", { name: "Save notes", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await edit.click();
  await expect(input).toHaveValue("Revised investigation");
  await input.fill("");
  await dialog.getByRole("button", { name: "Save notes", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(add).toHaveText("No");
  expect(saves).toBe(3);
});

test("preserve the notes draft after a failed save and pause auto-refresh while editing", async ({ page }) => {
  let failed = true;
  let gets = 0;
  let saves = 0;
  await page.clock.install();
  await page.route("**/v1/firewall/drop-patterns**", route => {
    if (route.request().method() === "PUT") {
      saves++;
      expect(route.request().postDataJSON()).toEqual({
        sample_event_id: event.event_id, notes: "New findings",
      });
      return route.fulfill(failed
        ? { status: 503, json: { error: "Database unavailable" } }
        : { json: { status: "ok", notes: "New findings" } });
    }
    gets++;
    return route.fulfill({ json: {
      ...data, items: [{ ...data.items[0], notes: "Prior findings" }],
    } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: `Edit notes for pattern ${event.event_id}` }).click();
  const dialog = page.getByRole("dialog", { name: "Edit investigation notes" });
  const input = dialog.getByRole("textbox", { name: "Investigation notes" });
  await expect(input).toHaveValue("Prior findings");
  await input.fill("New findings");
  const getsBefore = gets;
  await page.clock.fastForward(180000);
  expect(gets).toBe(getsBefore);
  await dialog.getByRole("button", { name: "Save notes", exact: true }).click();
  await expect(dialog.getByRole("alert", { name: "Notes save failed" })).toContainText("temporarily unavailable");
  await expect(input).toHaveValue("New findings");
  failed = false;
  await dialog.getByRole("button", { name: "Save notes", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  expect(saves).toBe(2);
  await page.getByRole("button", { name: `Edit notes for pattern ${event.event_id}` }).click();
  await expect(input).toHaveValue("New findings");
});
