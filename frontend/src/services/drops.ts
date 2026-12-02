import { api } from "@/services/api";
import type { PatternResponse, PatternSort } from "@/types/domain";

export async function listDrops(
  search: string,
  limit: number,
  offset: number,
  signal: AbortSignal,
  sort: PatternSort,
): Promise<PatternResponse> {
  const params = {
    limit,
    offset,
    search: search.trim() || undefined,
    sort,
  };
  const response = await api.get<PatternResponse>("/firewall/drop-patterns", { params, signal });
  return response.data;
}
