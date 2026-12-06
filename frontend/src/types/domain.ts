export type Action = "DROP" | "WOULD_DROP";
export type Direction = "ingress" | "egress";
export type Reason = "default-deny" | "rule-deny" | "malformed" | "unsupported-or-fragment" | "state-table-full" | "policy-unavailable";

export interface Endpoint {
  ip: string | null;
  port: number | null;
  local_description?: string | null;
}

export interface DropEvent {
  event_id: string;
  timestamp: string;
  timestamp_local: string;
  received_at: string;
  hostname: string;
  interface: string;
  action: Action;
  direction: Direction;
  ip_version: 4 | 6 | null;
  source: Endpoint;
  destination: Endpoint;
  protocol: number | null;
  sando_allowed: boolean;
  tcp_flags?: string[];
  packet_bytes: number;
  rule_id: string;
  policy_generation: number;
  reason: Reason;
}

export interface Summary {
  total: number;
  dropped: number;
  would_drop: number;
  hosts: number;
}

export interface DropResponse {
  status: "ok";
  server_time: string;
  items: DropEvent[];
  total: number;
  summary: Summary;
}

export type PatternSort = "count" | "first_seen" | "last_seen" | "hostname" | "action"
  | "client_ip" | "server_ip" | "server_port" | "protocol" | "rule_id";
export type SortDirection = "asc" | "desc";

export interface DropPattern {
  hidden: boolean;
  sando_allowed: boolean;
  notes: string;
  client_ip: string | null;
  server_ip: string | null;
  client_description?: string | null;
  server_description?: string | null;
  server_port: number | null;
  count: number;
  first_seen: string;
  last_seen: string;
  sample: DropEvent;
}

export interface PatternResponse {
  status: "ok";
  server_time: string;
  items: DropPattern[];
  total: number;
  summary: Summary;
}

export interface SandoEndpointStatus {
  url: string;
  last_attempt: string | null;
  last_sync: string | null;
  entry_count: number;
  error: string | null;
  cached: boolean;
  localhosts?: SandoEndpointStatus;
}

export interface SandoStatusResponse {
  status: "ok";
  items: SandoEndpointStatus[];
  refresh_interval_seconds: number;
  reclassifying: boolean;
  reclassification_error: string | null;
  server_time: string;
}
