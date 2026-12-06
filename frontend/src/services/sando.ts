import { api } from "@/services/api";
import type { SandoStatusResponse } from "@/types/domain";

export async function getSandoStatus(signal: AbortSignal): Promise<SandoStatusResponse> {
  const response = await api.get<SandoStatusResponse>("/sando/status", { signal });
  return response.data;
}
