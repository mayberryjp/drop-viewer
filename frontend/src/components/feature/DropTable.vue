<script setup lang="ts">
import { computed } from "vue";
import { formatTime } from "@/services/time";
import type { DropEvent, DropPattern, PatternSort, SortDirection } from "@/types/domain";

const props = defineProps<{
  items: DropPattern[];
  rankOffset: number;
  sort: PatternSort;
  sortDirection: SortDirection;
  selectedIds: string[];
  disabled: boolean;
}>();
const emit = defineEmits<{
  select: [event: DropEvent];
  sort: [column: PatternSort];
  "update:selectedIds": [ids: string[]];
  delete: [pattern: DropPattern];
}>();
const columns: { key: PatternSort; title: string }[] = [
  { key: "count", title: "Occurrences" },
  { key: "last_seen", title: "Last seen (UTC)" },
  { key: "first_seen", title: "First seen (UTC)" },
  { key: "hostname", title: "Host / interface (sample)" },
  { key: "action", title: "Action (sample)" },
  { key: "client_ip", title: "Client IP" },
  { key: "server_ip", title: "Destination" },
  { key: "server_port", title: "Service port" },
  { key: "protocol", title: "Protocol (sample)" },
  { key: "rule_id", title: "Rule / reason (sample)" },
];
const allSelected = computed(() => props.items.length > 0
  && props.items.every(item => props.selectedIds.includes(item.sample.event_id)));

function toggleAll(checked: boolean): void {
  emit("update:selectedIds", checked ? props.items.map(item => item.sample.event_id) : []);
}

function toggleRow(id: string, checked: boolean): void {
  emit("update:selectedIds", checked
    ? [...props.selectedIds, id]
    : props.selectedIds.filter(selected => selected !== id));
}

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
          <input
            type="checkbox"
            aria-label="Select all patterns on this page"
            :checked="allSelected"
            :indeterminate="selectedIds.length > 0 && !allSelected"
            :disabled="disabled"
            @change="toggleAll(($event.target as HTMLInputElement).checked)"
          />
        </th>
        <th scope="col">
          Rank
        </th>
        <th
          v-for="column in columns"
          :key="column.key"
          scope="col"
          :aria-sort="sort === column.key ? (sortDirection === 'asc' ? 'ascending' : 'descending') : 'none'"
        >
          <button
            type="button"
            class="column-sort"
            :disabled="disabled"
            @click="emit('sort', column.key)"
          >
            {{ column.title }}
            <v-icon
              v-if="sort === column.key"
              :icon="sortDirection === 'asc' ? 'mdi-arrow-up' : 'mdi-arrow-down'"
              size="small"
            />
          </button>
        </th>
        <th scope="col">
          Actions
        </th>
      </tr>
    </thead>
    <tbody>
      <tr
        v-for="(pattern, index) in items"
        :key="pattern.sample.event_id"
        class="event-row"
      >
        <td>
          <input
            type="checkbox"
            :aria-label="`Select pattern ${pattern.sample.event_id}`"
            :checked="selectedIds.includes(pattern.sample.event_id)"
            :disabled="disabled"
            @change="toggleRow(pattern.sample.event_id, ($event.target as HTMLInputElement).checked)"
          />
        </td>
        <td>{{ rankOffset + index + 1 }}</td>
        <td class="font-weight-bold">
          {{ pattern.count.toLocaleString() }}
        </td>
        <td
          class="mono"
          :title="pattern.last_seen.slice(0, 10)"
        >
          {{ formatTime(pattern.last_seen) }}
        </td>
        <td
          class="mono muted"
          :title="pattern.first_seen.slice(0, 10)"
        >
          {{ formatTime(pattern.first_seen) }}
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
        <td class="mono">
          {{ pattern.server_ip ?? 'Unavailable' }}
        </td>
        <td class="mono">
          {{ pattern.server_port ?? '-' }}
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
          <v-btn
            icon="mdi-delete-outline"
            variant="text"
            size="small"
            color="error"
            :disabled="disabled"
            :aria-label="`Delete pattern ${pattern.sample.event_id}`"
            @click="emit('delete', pattern)"
          />
        </td>
      </tr>
    </tbody>
  </v-table>
</template>
