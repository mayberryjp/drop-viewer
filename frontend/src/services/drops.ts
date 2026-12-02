import { api } from "@/services/api";
import type { PatternResponse, PatternSort, SortDirection } from "@/types/domain";

export async function listDrops(
  search: string,
  limit: number,
  offset: number,
  signal: AbortSignal,
  sort: PatternSort,
  sortDirection: SortDirection = "desc",
): Promise<PatternResponse> {
  const params = {
    limit,
    offset,
    search: search.trim() || undefined,
    sort,
    sort_direction: sortDirection,
  };
  const response = await api.get<PatternResponse>("/firewall/drop-patterns", { params, signal });
  return response.data;
}

export async function deletePatterns(sampleEventIds: string[]): Promise<number> {
  const response = await api.delete<{ status: "ok"; deleted: number }>("/firewall/drop-patterns", {
    data: { sample_event_ids: sampleEventIds },
  });
  return response.data.deleted;
}
