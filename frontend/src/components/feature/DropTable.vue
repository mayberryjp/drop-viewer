<script setup lang="ts">
import type { DropEvent } from "@/types/domain";
defineProps<{ items: DropEvent[] }>();
const emit = defineEmits<{ select: [event: DropEvent] }>();

function protocolName(protocol: number | null): string {
  if (protocol === null) return "Unknown";
  const names: Record<number, string> = { 1: "ICMP", 6: "TCP", 17: "UDP", 58: "ICMPv6" };
  return names[protocol] ?? String(protocol);
}
</script>

<template>
  <v-table aria-label="Firewall drop records">
    <thead>
      <tr>
        <th scope="col">
          Received / container time
        </th>
        <th scope="col">
          Host / interface
        </th>
        <th scope="col">
          Action
        </th>
        <th scope="col">
          Source
        </th>
        <th scope="col">
          Destination
        </th>
        <th scope="col">
          Protocol
        </th>
        <th scope="col">
          Rule / reason
        </th>
        <th scope="col">
          <span class="text-no-wrap">Details</span>
        </th>
      </tr>
    </thead>
    <tbody>
      <tr
        v-for="event in items"
        :key="event.event_id"
        class="event-row"
      >
        <td>
          <div class="mono">
            {{ event.received_at.slice(0, 10) }}
          </div>
          <div class="mono muted">
            {{ event.received_at.slice(11) }}
          </div>
        </td>
        <td>
          <div class="text-body-2">
            {{ event.hostname }}
          </div>
          <div class="mono muted">
            {{ event.interface }}
          </div>
        </td>
        <td>
          <v-chip
            :color="event.action === 'DROP' ? 'error' : 'warning'"
            size="small"
            variant="tonal"
          >
            {{ event.action === 'DROP' ? 'DROP' : 'WOULD DROP' }}
          </v-chip>
          <div class="direction-label muted mt-1">
            {{ event.direction }}
          </div>
        </td>
        <td>
          <div class="endpoint mono">
            <span>{{ event.source.ip ?? 'Unavailable' }}</span><span class="muted">port {{ event.source.port ?? '-' }}</span>
          </div>
        </td>
        <td>
          <div class="endpoint mono">
            <span>{{ event.destination.ip ?? 'Unavailable' }}</span><span class="muted">port {{ event.destination.port ?? '-' }}</span>
          </div>
        </td>
        <td>
          <div class="mono">
            {{ protocolName(event.protocol) }}
          </div>
          <div class="mono muted">
            {{ event.tcp_flags?.join(', ') || `${event.packet_bytes} B` }}
          </div>
        </td>
        <td>
          <div class="mono">
            {{ event.rule_id }}
          </div><div class="text-caption muted">
            {{ event.reason }}
          </div>
        </td>
        <td>
          <v-btn
            icon="mdi-arrow-top-right"
            variant="text"
            size="small"
            :aria-label="`View event ${event.event_id}`"
            @click="emit('select', event)"
          />
        </td>
      </tr>
    </tbody>
  </v-table>
</template>
