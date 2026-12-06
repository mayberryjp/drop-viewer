const names: Readonly<Record<number, string>> = {
  1: "ICMP",
  6: "TCP",
  17: "UDP",
  58: "ICMPv6",
};

export function protocolName(protocol: number | null): string {
  if (protocol === null) return "Unknown";
  return names[protocol] ?? String(protocol);
}
