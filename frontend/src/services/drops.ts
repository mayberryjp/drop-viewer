import { api } from "@/services/api";
import type { DropResponse, PatternResponse, PatternSort, SortDirection } from "@/types/domain";

export async function listDropEvents(
  search: string,
  limit: number,
  offset: number,
  signal: AbortSignal,
  includeSandoAllowed = false,
): Promise<DropResponse> {
  const response = await api.get<DropResponse>("/firewall/drops", {
    params: {
      search: search.trim() || undefined, limit, offset, include_hidden: true,
      include_sando_allowed: includeSandoAllowed,
    },
    signal,
  });
  return response.data;
}

export async function listDrops(
  search: string,
  limit: number,
  offset: number,
  signal: AbortSignal,
  sort: PatternSort,
  sortDirection: SortDirection = "desc",
  includeHidden = false,
  includeSandoAllowed = false,
): Promise<PatternResponse> {
  const params = {
    limit,
    offset,
    search: search.trim() || undefined,
    sort,
    sort_direction: sortDirection,
    include_hidden: includeHidden,
    include_sando_allowed: includeSandoAllowed,
  };
  const response = await api.get<PatternResponse>("/firewall/drop-patterns", { params, signal });
  return response.data;
}

export async function setPatternsHidden(sampleEventIds: string[], hidden: boolean): Promise<number> {
  const response = await api.patch<{ status: "ok"; updated: number }>("/firewall/drop-patterns", {
    sample_event_ids: sampleEventIds, hidden,
  });
  return response.data.updated;
}

export async function savePatternNotes(sampleEventId: string, notes: string): Promise<string> {
  const response = await api.put<{ status: "ok"; notes: string }>("/firewall/drop-patterns/notes", {
    sample_event_id: sampleEventId, notes,
  });
  return response.data.notes;
}
