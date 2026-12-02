export function formatTime(timestamp: string): string {
  return timestamp.slice(11, 19);
}

export function formatDateTime(timestamp: string): string {
  return `${timestamp.slice(0, 10)} ${formatTime(timestamp)}`;
}
