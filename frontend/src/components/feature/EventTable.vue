<script setup lang="ts">
import { protocolName } from "@/services/protocol";
import { formatDateTime } from "@/services/time";
import { formatHost } from "@/services/hosts";
import type { DropEvent } from "@/types/domain";

defineProps<{ items: DropEvent[] }>();
const emit = defineEmits<{ select: [event: DropEvent] }>();
const columns = [
  "Received (API local)", "Host", "Interface", "Action",
  "Direction", "Source IP", "Destination IP",
  "Dest port", "Protocol", "TCP flags", "Bytes", "Rule", "Reason",
  "Sando allowed", "Details",
];
</script>

<template>
  <v-table
    class="live-events-table"
    aria-label="Individual firewall drops, newest arrivals first"
  >
    <thead>
      <tr>
        <th
          v-for="column in columns"
          :key="column"
          :title="column"
          scope="col"
        >
          {{ column }}
        </th>
      </tr>
    </thead>
    <tbody>
      <tr
        v-for="(event, index) in items"
        :key="`${event.event_id}:${index}`"
        class="event-row"
      >
        <td
          class="mono"
          :title="event.received_at"
        >
          {{ formatDateTime(event.received_at) }}
        </td>
        <td :title="event.hostname">
          {{ event.hostname }}
        </td>
        <td
          class="mono"
          :title="event.interface"
        >
          {{ event.interface }}
        </td>
        <td :title="event.action === 'DROP' ? 'DROP' : 'WOULD DROP'">
          <v-chip
            :color="event.action === 'DROP' ? 'error' : 'warning'"
            size="small"
            variant="tonal"
          >
            {{ event.action === 'DROP' ? 'DROP' : 'WOULD DROP' }}
          </v-chip>
        </td>
        <td :title="event.direction">
          {{ event.direction }}
        </td>
        <td
          class="mono"
          :title="formatHost(event.source.ip, event.source.local_description)"
        >
          {{ formatHost(event.source.ip, event.source.local_description) }}
        </td>
        <td
          class="mono"
          :title="formatHost(event.destination.ip, event.destination.local_description)"
        >
          {{ formatHost(event.destination.ip, event.destination.local_description) }}
        </td>
        <td
          class="mono"
          :title="String(event.destination.port ?? '-')"
        >
          {{ event.destination.port ?? '-' }}
        </td>
        <td
          class="mono"
          :title="protocolName(event.protocol)"
        >
          {{ protocolName(event.protocol) }}
        </td>
        <td
          class="mono"
          :title="event.tcp_flags?.join(', ') || '-'"
        >
          {{ event.tcp_flags?.join(', ') || '-' }}
        </td>
        <td
          class="mono"
          :title="String(event.packet_bytes)"
        >
          {{ event.packet_bytes }}
        </td>
        <td
          class="mono"
          :title="event.rule_id"
        >
          {{ event.rule_id }}
        </td>
        <td :title="event.reason">
          {{ event.reason }}
        </td>
        <td :title="event.sando_allowed ? 'Yes' : 'No'">
          {{ event.sando_allowed ? 'Yes' : 'No' }}
        </td>
        <td>
          <v-btn
            variant="text"
            size="small"
            title="Details"
            :aria-label="`View event ${event.event_id}`"
            @click="emit('select', event)"
          >
            Details
          </v-btn>
        </td>
      </tr>
    </tbody>
  </v-table>
</template>

<style scoped>
.live-events-table :deep(table) {
  width: 100%;
  table-layout: fixed;
}

.live-events-table :deep(th),
.live-events-table :deep(td) {
  padding: 8px 6px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.live-events-table :deep(.v-chip),
.live-events-table :deep(.v-btn) {
  min-width: 0;
  max-width: 100%;
  height: auto;
  min-height: 28px;
  padding: 4px;
}

.live-events-table :deep(.v-chip__content),
.live-events-table :deep(.v-btn__content) {
  min-width: 0;
  display: block;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

@media (min-width: 900px) {
  .live-events-table :deep(th:nth-child(1)) { width: 13%; }
  .live-events-table :deep(th:nth-child(6)),
  .live-events-table :deep(th:nth-child(7)) { width: 10%; }
  .live-events-table :deep(th:nth-child(8)),
  .live-events-table :deep(th:nth-child(10)) { width: 5%; }
  .live-events-table :deep(th:nth-child(9)),
  .live-events-table :deep(th:nth-child(14)),
  .live-events-table :deep(th:nth-child(15)) { width: 6%; }
  .live-events-table :deep(th:nth-child(11)) { width: 4%; }
}

@media (max-width: 600px) {
  .live-events-table :deep(th),
  .live-events-table :deep(td) {
    padding: 8px 2px;
  }
}
</style>
