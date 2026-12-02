import { api } from "@/services/api";
import type { DropResponse } from "@/types/domain";

export async function listDrops(
  search: string,
  limit: number,
  offset: number,
  signal: AbortSignal,
): Promise<DropResponse> {
  const params = {
    limit,
    offset,
    search: search.trim() || undefined,
  };
  const response = await api.get<DropResponse>("/firewall/drops", { params, signal });
  return response.data;
}
