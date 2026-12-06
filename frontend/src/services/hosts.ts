export function formatHost(ip: string | null, description?: string | null): string {
  if (ip === null) return "Unavailable";
  return description?.trim() ? `${description.trim()} (${ip})` : ip;
}
