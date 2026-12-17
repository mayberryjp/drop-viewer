# Drop Viewer

A small firewall drop receiver with pattern and live-event dashboards.

Frontend API requests have a 60-second timeout. Batch-size and request-body
limits are unchanged; deployment proxies may impose their own shorter timeouts.

- **Backend:** Python 3.12+, Bottle, Waitress, Pydantic, SQLAlchemy and Alembic.
- **Storage:** file-backed SQLite, WAL mode, atomic batches, unique event IDs.
- **Frontend:** Vue 3, TypeScript, Vite, Vuetify, Pinia and Vue Router.
- **Deployment:** separate non-root API and Nginx containers; one persistent data volume.

All pages use the available browser width, without boxed table cards or inner
table scroll areas. Tables grow with their rows and use page scrolling; wide
Patterns and Sando tables can scroll horizontally with the page on narrow screens.
Dialogs remain bounded so event details and editing controls stay focused.

The **Patterns** tab (`/`) ranks aggregated connection drop patterns, not individual log lines.
Each row shows its occurrence count, inferred client and destination/service,
first/last seen packet times, and drop rule/reason. Click a data column header to
sort; click again to reverse direction. Occurrences descending is the default.
Aggregation and sorting happen in SQLite
across all matching events before applying the explicit 50-pattern pages.
Normalized connection dimensions are SQLite-generated columns with a covering
index for aggregation; hidden-pattern lookups have a matching composite index.
The indexes are maintained automatically as events arrive. Existing databases
are upgraded at backend startup without deleting events, visibility settings,
or notes. The first upgraded startup builds the index over existing history
and can take longer; allow it to finish before sending viewer requests.
One sample event remains available for full details in an opaque dialog.
Press Enter to search by host/IP/interface/rule/event ID, or Escape to clear.
Loading, empty, API-error, retry and stale-data states are visible.
One-minute auto-refresh pauses beyond page one, in hidden tabs, and while
inspecting a sample event, selecting rows, confirming hiding, or editing notes.
Use a row's hide button or select rows and choose **Hide selected**.
The confirmation closes as soon as hiding is saved, while the table reloads.
If hiding fails, the popup stays open with an error so you can retry.
Select-all applies to the current page. Hiding does not delete underlying logs and
suppresses the entire connection pattern, including future matching events.
Enable **Show hidden** to include hidden patterns, marked **Hidden**, then use
their restore buttons or **Restore selected** to bring them back to the default view.
Visibility changes and the toggle reset to page one and refresh counts.
Hidden settings persist in SQLite across restarts and are shared by all viewers;
they are not per-browser or per-user. No delete action is exposed.

The **Notes** column shows **Yes** or **No** for each pattern. Click it to open
an opaque investigation-notes editor, then **Save notes** or **Cancel**.
Notes support multiple lines of plain text; clear the text and save to remove them.
Failed saves keep the draft open with an error so you can retry.
Notes persist in SQLite across restarts, are shared by all viewers, and stay
with the normalized connection pattern through new matching events, hiding,
restoring, searching, and pagination.

The **Live drops** tab (`/live`) displays individual stored events in structured
columns, newest arrival first, with full JSON available through **Details**.
The table shows only the received timestamp, with compact **Dest port** and
**Protocol** headers. Packet time, event ID, policy generation, source port,
and IP version are available in **Details**, not as table columns.
Both tables display protocol names: ICMP (1), TCP (6), UDP (17), and ICMPv6 (58).
Other protocol numbers remain numeric; null protocols display **Unknown**.
The full event JSON in **Details** keeps the original numeric protocol.
Columns stay on one line and use ellipsis when values do not fit; hover for the
full value or open **Details**. The table expands with its rows and uses normal
page scrolling, without an inner scroll area.
Repeated drops remain separate rows; this view does not group or deduplicate
events, and includes events belonging to hidden patterns. The existing ingestion
contract still ignores retries of the same event ID.
It polls the raw-events API every two seconds on page one while the browser tab
is visible. **Pause live** freezes automatic refresh; **Resume live** returns to
page one and refreshes immediately. Search and 50-event pages allow browsing
history; auto-refresh pauses beyond page one. Manual refresh, empty, error,
retry, and stale-data states remain available. Packet and arrival times use
the API container's local timezone.

## Retention

Stored drops are retained for **7 days from their received time**, not their
packet timestamp. The backend permanently deletes older events **at startup
and every 24 hours while running**, including hidden events. Events exactly
at the cutoff are kept. Because cleanup is daily, an event can remain for up
to one extra day before the next cleanup.

When a pattern has no remaining events, its investigation notes and hidden
setting are also deleted. Metadata for patterns with retained events stays
intact. A later event for an expired pattern starts without prior notes or
hidden settings. Cleanup commits events and orphaned metadata together;
counts and failures are logged. A startup cleanup failure prevents startup;
a scheduled database failure rolls back and retries at the next daily cleanup.

Existing databases receive an indexed, normalized UTC arrival key at startup,
preserving the original local arrival timestamp. The first upgrade backfills
existing history and may take longer. SQLite reuses deleted space for future
events; cleanup does not shrink the database file.

## Run with Docker (PowerShell)

Run these commands from the project root. Choose a token once and save it securely
for your exporter; do not generate a different one every time you restart the app.

```powershell
$env:INGEST_TOKEN = [Convert]::ToHexString([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32)); $env:TZ = "Asia/Tokyo";
docker build -t drop-viewer-backend:dev .\backend; if ($LASTEXITCODE -ne 0) { throw "Backend image build failed" };
docker build -t drop-viewer-frontend:dev .\frontend; if ($LASTEXITCODE -ne 0) { throw "Frontend image build failed" };
docker compose -f docker-compose.backend.yml up -d;
```

Set `BACKEND_URL` to your backend's actual address, reachable **from the browser**,
then start the frontend:

```powershell
$env:BACKEND_URL = "http://localhost:8000";
docker compose -f docker-compose.frontend.yml up -d;
```

For example, set `$env:BACKEND_URL` in the shell before that command. Use an HTTP
or HTTPS origin including the API port if needed, without a path or trailing slash.
There is deliberately no default backend hostname, IP address or shared network.

Open **http://localhost:3030**. Send exporter batches to
**http://localhost:8000/v1/firewall/drops** with your bearer token.
The browser calls the backend directly; frontend port 3030 does not proxy API requests.

Deployment is split into `docker-compose.backend.yml` and
`docker-compose.frontend.yml`; no `.env` file is needed. Both reference already-built
images. SQLite is embedded in the backend, with its own persistent volume.
Optional security overrides, capability settings, restart policies, and settings
that duplicate API defaults are omitted.

The files use different project names and independent networks. They can run on
different hosts. Configure routing, published API binding and firewall access for
your deployment; the browser reaches the API at `BACKEND_URL`, not through Nginx.
For remote viewers, use a backend hostname or IP reachable from their machines,
not `localhost` or a Docker-only service name. An HTTPS frontend requires an HTTPS
backend to avoid browser mixed-content blocking.

The Docker publish workflow runs quality checks and builds both images on `main` and on manual dispatch,
using the supplied standards' Docker Hub namespace (`mayberry4477`) and immutable
commit-SHA tags alongside `latest`. Configure `DOCKERHUB_USERNAME` and
`DOCKERHUB_TOKEN` as repository secrets before enabling publishing; change the
namespace if needed. No separate backend CI workflow is included, per the standards.

### Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `INGEST_TOKEN` | Required | Nonempty ASCII token without outer spaces; no minimum length. Authenticates ingestion only. A long, securely generated token is recommended. |
| `TZ` | `Asia/Tokyo` in Compose | API container's local timezone for arrival timestamps and displayed packet/first/last seen times; set any installed IANA timezone. |
| `API_PORT` | `8000` | Published backend port. |
| `WEB_PORT` | `3030` | Published frontend port. |
| `DATABASE_URL` | `sqlite:////data/drops.db` in Compose | Backend file-backed SQLite URL. Local Python default: `sqlite:///drops.db`. |
| `API_LISTEN_ADDRESS` | `0.0.0.0` in Compose | API bind address inside the container. Local Python default: `127.0.0.1`. |
| `MAX_BODY_BYTES` | `2097152` | API request-body limit; add to backend Compose environment to override. |
| `LOG_LEVEL` | `INFO` | API default; add to backend Compose environment if needed. |
| `SANDO_URLS` | Empty (disabled) | Comma-separated HTTP(S) Sando origins reachable from the backend, without paths, credentials, query strings, or fragments. |
| `TRUSTED_MANAGEMENT_HOSTS` | Empty (disabled) | Comma-separated IPv4/IPv6 addresses. Excludes TCP FIN/RST packets to these destinations from Patterns only. |
| `BACKEND_URL` | Required | HTTP(S) API origin reachable from the browser, with no path or trailing slash. Served as public runtime configuration; never include credentials. |

`TZ`, `INGEST_TOKEN`, `API_PORT`, `WEB_PORT`, `BACKEND_URL`, `SANDO_URLS`, and
`TRUSTED_MANAGEMENT_HOSTS` support shell overrides.
Change the remaining values in the relevant Compose file; add API overrides only
when needed. Recreate containers after changes.
The frontend contains no tokens, credentials or hardcoded production hostnames.

**Private network only:** Viewer read, visibility-setting, and notes access are deliberately unauthenticated.
Published ports bind to `127.0.0.1` by default. To receive logs from another host,
change the API binding to a specific private interface, restrict it with firewall
rules, and use an HTTPS reverse proxy. Do not expose either port publicly without
adding viewer access control. CORS allows all origins per the supplied standards;
it is not an access-control mechanism.

## Trusted management closing traffic

Configure the trusted management destination IPs in the backend environment:

```powershell
$env:TRUSTED_MANAGEMENT_HOSTS = "192.168.5.12,192.168.5.7"; docker compose -f docker-compose.backend.yml up -d;
```

Append additional hosts to this comma-separated list. Values must be individual
IPv4 or IPv6 addresses, not hostnames, CIDRs, or wildcards. Equivalent IPv6
representations are normalized for matching.

Only **TCP packets containing FIN or RST** whose **actual packet destination**
is trusted are excluded from Patterns. This does not use the inferred server
IP or require a particular direction or port. ACK-only and SYN packets remain
visible, as do closing packets whose trusted host is only the source.
This is a packet-flag filter, not connection-state tracking.

Excluded events remain stored and available in **Live drops** under its existing
filters. Nothing is deleted, and `sando_allowed` is not changed by management
trust. Exclusion happens before grouping, counts, pagination, and first/last seen
calculations. A mixed pattern remains visible for its non-closing events.
**Show hidden** and **Show Sando allowed** do not override this separate filter.

The backend migration adds a separate internal `management_closing` flag and
updates the pattern indexes so filtering does not require parsing every event's
JSON on each viewer request. New events are classified at ingestion. The existing
bounded history worker reclassifies stored events at startup using the configured
host list; it also maintains both classifications when Sando rules change.
Changing or clearing the host list takes effect after recreating the backend.
Clearing it restores previously excluded events to Patterns, subject to normal
Sando and manually hidden filters. Notes, visibility settings, original payloads,
event IDs, and arrival timestamps are preserved.

## Sando awareness

Configure one or more Sando instances in the backend Compose environment:

```powershell
$env:SANDO_URLS = "http://sando.farm.mayberry.farm:8044,http://another-sando:8044"; docker compose -f docker-compose.backend.yml up -d;
```

The backend reads each instance's `GET /api/ignorelist` at startup and every
minute, using ETag conditional requests when available. A successful **304**
does not download the list, rewrite cached rules, or rescan event history.
Even a changed ETag does not trigger history scanning when the effective rules
are unchanged. Viewer polling stays at two seconds for Live drops and one minute
for Patterns. No Sando requests
are made during ingestion or viewer reads. Requests time out after 60 seconds
per endpoint; redirects are not followed and responses are limited to 16 MiB.
The GET API requires no authentication in the current Sando contract.

The same startup/one-minute worker also imports `GET /api/localhosts` from
each configured instance, with independent ETag caching and sync status.
Only IP addresses (including `ip6_address`) and `local_description` are cached;
other host metadata is not imported. Patterns and Live drops show
`local_description (IP address)` inside their existing IP cells and tooltips,
without additional columns. Unknown or unnamed hosts keep their bare IP.
Descriptions are applied on reads, so renames/removals update existing history
without rewriting events or changing policy classification, sorting, or grouping.
Search continues to use the recorded event fields, not host descriptions.
If instances disagree about an IP, the first nonempty description in `SANDO_URLS`
order wins. Failed host imports retain the last successful cache across restarts,
independently of policy imports; removing an instance removes its cached names.
The Sando imports page includes host counts, times, and failures within its
existing columns. Host requests use the same timeout and size limit as policies.

An event is `sando_allowed` when **any** configured instance's rule matches.
Matching follows Sando's directed service/reply semantics in **both directions**:
the source and destination IPs and destination service port match the forward
packet, or the reversed IP pair and source service port match its reply.
The IP protocol must also match. Each rule field supports `*`; numeric strings
are accepted for ports and protocols, and equivalent IPv6 addresses are normalized.
Matching uses recorded packet endpoints, not the pattern table's low-port heuristic.
Sando's ignore list is an approval signal here, not proof that the firewall permits traffic.

Classification is stored in a separate non-null boolean column, not in the
exporter's original payload. The startup migration adds it with `false` for
existing records and creates persistent per-endpoint policy snapshots without
deleting events, notes, or hidden settings. Startup refresh classifies existing
history; subsequent policy changes publish the cached policy atomically and
select historical candidates using only added and removed rules, rather than
loading and validating every stored event. Candidate selection preserves forward
and reply matching, wildcards, and equivalent IPv6 spellings; final approval
still uses the complete current policy, including overlapping rules.
Candidates are reclassified in batches of up to 1,000 events. Startup and retries
after a failed batch use a full pass to repair any partially classified history.
Broad rule changes can still affect all events. Classification logs report full
or incremental mode, candidate counts, updated counts, and elapsed time.
History matching does not
hold the ingestion lock or a long-running write transaction. During a refresh,
historical flags and counts update progressively; new events immediately use
the current cached policy. A failed history batch rolls back that batch, reports
an error on the status page, and retries on the next import even with an unchanged
ETag. Event IDs, original
payloads, timestamps, and retry deduplication remain unchanged.

If an endpoint fails or returns an invalid list, its **entire last successful
list is retained**, including across backend restarts, and the failure is logged.
Other instances still refresh and ingestion continues. An instance with no
successful list cannot approve events until it recovers. Removing an instance
from `SANDO_URLS` removes its cached approvals at the next startup; clearing the
variable disables Sando classification and resets stored flags to `false`.

Both read APIs and dashboards exclude Sando-allowed events by default, without
deleting them. Each dashboard has a separate **Show Sando allowed** checkbox
and a **Sando allowed** Yes/No column. This filter is independent of manually
hidden patterns; Live drops still includes manually hidden patterns.
Use `include_sando_allowed=true` in either read API to include approved events.
Filtering precedes aggregation, so default counts and first/last seen include
only unapproved events. Mixed patterns remain visible for their unapproved
occurrences. A pattern's `sando_allowed` is true only when **all events in that
filtered aggregate** are approved; its sample carries the sample event's own flag.

### Import status

The **Sando imports** tab (`/sando`) lists every configured endpoint, its last
successful sync, imported ignore-list entry count, last attempt, and any failure.
Successful unchanged-list (304) checks advance the last sync time. Failed checks
keep the last successful time and count and indicate whether a cached list is
available. Counts include every entry imported from that endpoint, not just
unique rules across all endpoints. Times use the API container's local timezone.

Status timestamps, counts, and endpoint errors persist across backend restarts.
Existing policy snapshots are migrated with their known entry counts but without
inventing a previous sync time; the page shows **Not recorded** until the next
successful check. An endpoint with no successful import shows **Never**.
The page also reports historical classification progress or failures separately.
It refreshes every minute while visible; **Refresh** only reads status and never
starts a Sando import.

`GET /v1/sando/status` returns `items` with `url`, `last_attempt`, `last_sync`,
`entry_count`, `error`, and `cached`, plus `refresh_interval_seconds`,
`reclassifying`, `reclassification_error`, and `server_time`.
It is read-only and unauthenticated like the other private-network viewer APIs.

The startup migration also adds Sando-filtered indexes for pattern aggregation,
event summaries, and newest-arrival pagination. This avoids repeated payload
lookups during default pattern scans and sorting the full matching history for
each live page. Building these indexes over existing history can take time on
the first upgraded startup; allow migrations to complete before sending requests.

## Ingestion contract

`POST /v1/firewall/drops`

```http
Content-Type: application/json
Authorization: Bearer <INGEST_TOKEN>
```

```json
{
  "schema_version": 1,
  "events": [
    {
      "event_id": "ea39c6c0-7de7-47cb-b8d7-258978501edf",
      "timestamp": "2026-12-02T09:00:00.123456789Z",
      "hostname": "docker-host-01",
      "interface": "veth_app",
      "action": "DROP",
      "direction": "ingress",
      "ip_version": 4,
      "source": { "ip": "10.0.0.2", "port": 42000 },
      "destination": { "ip": "203.0.113.10", "port": 443 },
      "protocol": 6,
      "tcp_flags": ["SYN"],
      "packet_bytes": 60,
      "rule_id": "deny-external-https",
      "policy_generation": 1,
      "reason": "rule-deny"
    }
  ]
}
```

- Every event in a batch is validated before any inserts; inserts commit together.
- 1-500 events per request; more than 500 or an oversized body returns **413**.
- **204**, with no body, means the complete batch committed, including duplicate IDs.
- Event IDs are UUIDs, normalized before deduplication. Retrying an accepted event
  never changes its payload or original arrival time: **first accepted record wins**.
- **400** rejects malformed JSON, unsupported schema versions, extra fields, invalid
  events, non-JSON content types, and empty batches. No partial acceptance.
- **401** with `WWW-Authenticate: Bearer` rejects missing or invalid credentials.
- **503** with `Retry-After: 5` reports database failures; the batch is rolled back.
  Exporters should retry transient 5xx failures with backoff.
- No application rate limiter is enabled. If a deployment proxy emits **429**,
  exporters should honor its `Retry-After`.
- Fields are strict (no string-to-number or boolean-to-integer coercion).
  Ports: 0-65535; protocol: 0-255; bytes/generation: nonnegative integers.
  Nullable fields must be explicitly present. `tcp_flags` is optional for TCP
  and must be omitted for non-TCP; only the eight documented, unique flags are accepted.
  IP addresses are validated and must match a supplied `ip_version`.
- Valid reasons: `default-deny`, `rule-deny`, `malformed`,
  `unsupported-or-fragment`, `state-table-full`, `policy-unavailable`.
- Direction follows the exporter contract: **ingress = container to network**,
  **egress = network to container**.

### Timestamps

The API adds `received_at`: its arrival time in the backend container's local
timezone, stored as an ISO8601 string with the numeric UTC offset, not a naive
SQLite datetime. The UI displays event dates and times as `YYYY-MM-DD HH:MM:SS`;
dates are always visible, not hidden in tooltips. First/last seen, packet details,
and the refresh timestamp use the **API container's local timezone**, never the
browser's timezone. Received times retain their recorded container-local timezone.
The API adds `timestamp_local` alongside each event's unchanged original
`timestamp`, and `server_time` to read responses for the refresh indicator.
Local packet timestamps preserve nanoseconds and include a numeric UTC offset.
Changing `TZ` changes displayed packet times on the next read and affects future
arrival timestamps; previously stored arrival offsets remain unchanged.
The sample's diagnostic JSON retains the original event timestamp.

The exporter's `timestamp` is retained separately, unchanged, including up to
nine fractional digits. It describes packet time, not API arrival time.
UTC RFC3339 timestamps ending in `Z` or `+00:00` are accepted. A zero-padded
nanosecond key supports exact event-time filtering without SQLite/JavaScript
datetime precision loss.

## Read API

### Aggregated connection patterns

`GET /v1/firewall/drop-patterns` powers the dashboard:

```json
{
  "status": "ok",
  "items": [
    {
      "client_ip": "10.0.0.2",
      "server_ip": "203.0.113.10",
      "server_port": 443,
      "hidden": false,
      "sando_allowed": false,
      "notes": "",
      "count": 1234,
      "first_seen": "2026-12-02T18:00:00.123456789+09:00",
      "last_seen": "2026-12-02T19:00:00.000000000+09:00",
      "sample": {}
    }
  ],
  "total": 1,
  "server_time": "2026-12-02T19:01:00.000000+09:00",
  "summary": { "total": 1234, "dropped": 1234, "would_drop": 0, "hosts": 1 }
}
```

`sample` above is abbreviated: it contains a complete original event plus
`received_at`, `timestamp_local`, and `sando_allowed`, using the most recently inserted matching
event in that pattern.
`total` counts patterns; `summary` counts matching events, not patterns.

- If both ports are known, the endpoint with the lower port is inferred to be
  the destination/server. Reverse packets are flipped into that orientation.
  The client port is excluded from grouping, so changing ephemeral ports merge.
- Equal or missing ports retain the recorded source/destination orientation.
  Port zero is a known port. This is a heuristic, not authoritative service
  detection; unusual high-port services may be inferred incorrectly.
- A pattern groups **only** by the normalized source/client IP,
  destination/server IP and destination/server port tuple. Hostname, container
  interface, protocol, IP version, action, rule, reason, flow direction, TCP
  flags, packet size, policy generation and client port do not split patterns.
  Host/interface, action, protocol and rule/reason columns describe only the
  sample event, not every event in the aggregate.
- Occurrences count unique accepted event IDs; retrying the same ID cannot
  inflate counts. Existing stored events are included without a migration.
- `first_seen` and `last_seen` are minimum/maximum **packet times**, rendered
  in the API container's local timezone with numeric offsets and nanosecond
  precision, not arrival times. Comparisons, filtering and sorting still use the
  original UTC nanosecond keys, including across daylight-saving transitions.
- `sort=count` (default) ranks by occurrences descending, then last seen.
  `sort=last_seen` ranks by last seen descending, then occurrences.
  Other sortable fields: `first_seen`, `hostname`, `action`, `client_ip`,
  `server_ip`, `server_port`, `protocol`, `rule_id`.
  `sort_direction=asc|desc` controls the primary column (default `desc`).
  Sample columns sort by the sample event; IPs sort lexically and protocols numerically.
  Host/interface sorts by hostname; rule/reason sorts by rule ID.
  The newest sample insertion ID breaks remaining ties deterministically.
- All filters and pagination parameters in the raw API table below also apply.
  Filtering happens **before** grouping; counts and first/last seen reflect only
  matching events. For example, an event-ID search narrows a pattern to that event.
- Omitting pagination returns all patterns. The dashboard requests 50 at a time.
  The page, pattern count and event summary share one database snapshot.

Aggregation is computed from stored events on demand; no retention window or
client-side page sampling is applied. Large databases may need query tuning.

### Hiding and restoring patterns

`PATCH /v1/firewall/drop-patterns` accepts JSON:

```json
{ "sample_event_ids": ["ea39c6c0-7de7-47cb-b8d7-258978501edf"], "hidden": true }
```

Provide 1-1000 sample UUIDs from pattern rows. The API resolves their normalized
connection tuples using the same logic as aggregation, then atomically saves
their hidden state, independent of filters. Null endpoints,
port zero and reversed flows use the same grouping rules. Missing sample IDs
are ignored (safe to retry); an invalid selection returns **400**.
Set `hidden` to `false` to restore the selected patterns. The response is
`{ "status": "ok", "updated": 2 }`, counting patterns whose visibility changed.
Repeating a request is safe. Database errors return **503** without committing.
No events are removed or modified; duplicate event IDs retain their original
deduplication behavior. Future matching events remain hidden until restoration.
The former `DELETE` endpoint is no longer available (**405**).
Both read endpoints exclude hidden patterns and their occurrences by default.
Use `include_hidden=true` to include them in results, totals, and summaries.
Aggregated rows include a `hidden` boolean for their saved visibility state.
Visibility metadata persists in the same database as events; migrations run at startup.

### Investigation notes

`PUT /v1/firewall/drop-patterns/notes` accepts JSON:

```json
{
  "sample_event_id": "ea39c6c0-7de7-47cb-b8d7-258978501edf",
  "notes": "Checked the destination service.\nInvestigating the firewall rule."
}
```

The sample UUID resolves to the same normalized connection tuple used for
aggregation, regardless of search filters or hidden state. Saving replaces that
pattern's notes, not the sample event. Notes are plain text; leading/trailing
whitespace is trimmed and empty text clears them. The response is
`{ "status": "ok", "notes": "..." }` with the saved text.
Pattern read responses include `notes` (an empty string when no notes exist).
New matching events retain the notes even when the displayed sample changes.
Concurrent editors use last-save-wins behavior. No event payloads are changed.
Invalid fields/types or UUIDs return **400**, a missing sample returns **404**,
and database failures return **503** without committing.
The existing `MAX_BODY_BYTES` request limit also applies to notes.
An additive startup migration creates notes storage without changing existing logs
or hidden settings.

### Raw events (compatibility / diagnostics)

`GET /v1/firewall/drops` returns:

```json
{
  "status": "ok",
  "items": [],
  "total": 0,
  "server_time": "2026-12-02T19:01:00.000000+09:00",
  "summary": { "total": 0, "dropped": 0, "would_drop": 0, "hosts": 0 }
}
```

Each item contains the original event plus `received_at`, `timestamp_local`, and `sando_allowed`.
All counts refer to
the entire filtered result, not just the current page. Results are ordered by
insertion ID, newest arrival first. Supported query parameters:

| Parameter | Meaning |
| --- | --- |
| `search` | Literal substring of hostname, interface, source/destination IP, rule ID or event ID. |
| `hostname` | Exact hostname. |
| `action`, `direction`, `reason` | Exact documented enum value. |
| `protocol` | IP protocol number, 0-255. |
| `since`, `until` | Inclusive **packet-time** bounds, UTC RFC3339, nanosecond precision. |
| `limit` | Opt-in page size, 1-1000. |
| `offset` | Opt-in nonnegative offset. |
| `include_hidden` | `true` includes hidden patterns/events; `false` (default) excludes them. |
| `include_sando_allowed` | `true` includes Sando-approved events; `false` (default) excludes them before aggregation and pagination. |

Per the backend standards, omitting pagination returns all matching records.
The raw endpoint remains available for diagnostics; the SPA uses patterns instead.
Offset pagination can shift when
new events arrive; refresh or return to page one to see the newest records.

`GET /health` checks the process; `GET /ready` checks the owned SQLite table.
JSON error envelope: `status`, `code`, `error`, and optional `detail`.
Request logs include method, path, status, duration and a generated request ID,
never authorization headers or event payloads.

## Local development (PowerShell)

Install Python 3.12+ and Node.js 24 LTS (Node.js 22.12+ also supports this Vite version).
Run from the project root:

```powershell
py -3.13 -m venv .venv; .\.venv\Scripts\python.exe -m pip install -e ".\backend[dev]";
Set-Location frontend; npm ci; Set-Location ..;
```

Start the backend in one terminal. Migrations run before Waitress starts;
failure prevents startup. **Run backend commands from the backend directory**
so Alembic can find its migration configuration.

```powershell
$env:INGEST_TOKEN = [Convert]::ToHexString([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32)); Set-Location backend; ..\.venv\Scripts\python.exe -m drop_viewer.main;
```

Then start the frontend in another terminal:

```powershell
Set-Location frontend; npm run dev;
```

The browser calls `http://127.0.0.1:8000/v1` directly locally. Change
`frontend/public/config.js` to use another local API origin. In Docker, Nginx serves
`/config.js` using `BACKEND_URL` at container startup, without rebuilding the image.
Neither Vite nor Nginx proxies API requests. VS Code tasks are provided for running/building the components
and running backend tests; the backend task requires `INGEST_TOKEN` in its environment.
`BUILD_SOURCEMAPS=true` enables frontend sourcemaps at build time (off by default).

### Quality checks

Backend, from the project root:

```powershell
Set-Location backend; ..\.venv\Scripts\python.exe -m ruff check .; ..\.venv\Scripts\python.exe -m mypy src; ..\.venv\Scripts\python.exe -m bandit -r src; ..\.venv\Scripts\python.exe -m pytest; Set-Location ..;
```

Frontend, from the project root:

```powershell
Set-Location frontend; npm run lint; npm run typecheck; npm run test:unit; npm run build; npx playwright install chromium; npm run test:e2e; Set-Location ..;
```

Browser tests start their own Vite server and mock API responses for deterministic
aggregate-table/sort/pagination/sample-details/search/hiding/restoring/notes/error/retry checks.
Set `E2E_BASE_URL` to test an existing
frontend instead. Backend tests use isolated temporary SQLite files and actual
Alembic migrations, including concurrent retries and transaction rollback.

## Operations and data

- The named volume `drop-viewer-backend_drop-data` contains the SQLite database and WAL files.
  No retention policy silently deletes records; monitor disk usage.
- Run one backend replica for this SQLite deployment. This is a small-host
  dashboard, not a distributed high-throughput log analytics system.
- Back up with SQLite's online backup API, or stop the backend before copying
  the database. Do not copy only the main file while WAL writes are active.
- Run `docker compose -f docker-compose.backend.yml stop` and
  `docker compose -f docker-compose.frontend.yml stop` separately to stop services.
  Replace `stop` with `down` to remove each project's containers/network while
  preserving the backend volume.
  Do not remove the data volume unless you intend to delete the records.
- To roll out changes: back up, rebuild images and rerun each component's startup command.
  The initial Alembic migration is `0001`; later schema changes need new migrations.
- Rollback: stop writers, restore a compatible database backup and previous images.
- Supervisor is unnecessary: each container has one long-running process, and
  migrations run synchronously before the API to prevent startup races.
- PostgreSQL-specific schemas/drivers and worker infrastructure are intentionally omitted.
