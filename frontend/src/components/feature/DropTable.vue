<script setup lang="ts">
import type { DropEvent, DropPattern } from "@/types/domain";
defineProps<{ items: DropPattern[]; rankOffset: number }>();
const emit = defineEmits<{ select: [event: DropEvent] }>();

function protocolName(protocol: number | null): string {
  if (protocol === null) return "Unknown";
  const names: Record<number, string> = { 1: "ICMP", 6: "TCP", 17: "UDP", 58: "ICMPv6" };
  return names[protocol] ?? String(protocol);
}
</script>

<template>
  <v-table aria-label="Ranked firewall drop patterns">
    <thead>
      <tr>
        <th scope="col">
          Rank
        </th>
        <th scope="col">
          Occurrences
        </th>
        <th scope="col">
          Last / first seen (UTC)
        </th>
        <th scope="col">
          Host / interface (sample)
        </th>
        <th scope="col">
          Action (sample)
        </th>
        <th scope="col">
          Client IP
        </th>
        <th scope="col">
          Destination / service
        </th>
        <th scope="col">
          Protocol (sample)
        </th>
        <th scope="col">
          Rule / reason (sample)
        </th>
        <th scope="col">
          Sample
        </th>
      </tr>
    </thead>
    <tbody>
      <tr
        v-for="(pattern, index) in items"
        :key="pattern.sample.event_id"
        class="event-row"
      >
        <td>{{ rankOffset + index + 1 }}</td>
        <td class="font-weight-bold">
          {{ pattern.count.toLocaleString() }}
        </td>
        <td>
          <div class="mono">
            {{ pattern.last_seen }}
          </div>
          <div class="mono muted">
            {{ pattern.first_seen }}
          </div>
        </td>
        <td>
          <div class="text-body-2">
            {{ pattern.sample.hostname }}
          </div>
          <div class="mono muted">
            {{ pattern.sample.interface }}
          </div>
        </td>
        <td>
          <v-chip
            :color="pattern.sample.action === 'DROP' ? 'error' : 'warning'"
            size="small"
            variant="tonal"
          >
            {{ pattern.sample.action === 'DROP' ? 'DROP' : 'WOULD DROP' }}
          </v-chip>
        </td>
        <td class="mono">
          {{ pattern.client_ip ?? 'Unavailable' }}
        </td>
        <td>
          <div class="endpoint mono">
            <span>{{ pattern.server_ip ?? 'Unavailable' }}</span>
            <span class="muted">port {{ pattern.server_port ?? '-' }}</span>
          </div>
        </td>
        <td class="mono">
          {{ protocolName(pattern.sample.protocol) }}
        </td>
        <td>
          <div class="mono">
            {{ pattern.sample.rule_id }}
          </div>
          <div class="text-caption muted">
            {{ pattern.sample.reason }}
          </div>
        </td>
        <td>
          <v-btn
            icon="mdi-arrow-top-right"
            variant="text"
            size="small"
            :aria-label="`View sample event ${pattern.sample.event_id}`"
            @click="emit('select', pattern.sample)"
          />
        </td>
      </tr>
    </tbody>
  </v-table>
</template>
