<script setup lang="ts">
import { computed } from "vue";
import { protocolName } from "@/services/protocol";
import { formatDateTime } from "@/services/time";
import { formatHost } from "@/services/hosts";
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
  hide: [pattern: DropPattern];
  restore: [pattern: DropPattern];
  notes: [pattern: DropPattern];
}>();
const columns: { key: PatternSort; title: string }[] = [
  { key: "count", title: "Occurrences" },
  { key: "last_seen", title: "Last seen" },
  { key: "first_seen", title: "First seen" },
  { key: "hostname", title: "Host / interface" },
  { key: "action", title: "Action" },
  { key: "client_ip", title: "Client IP" },
  { key: "server_ip", title: "Destination" },
  { key: "server_port", title: "Service port" },
  { key: "protocol", title: "Protocol" },
  { key: "rule_id", title: "Rule / reason" },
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
          Notes
        </th>
        <th scope="col">
          Sando allowed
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
        <td>
          {{ rankOffset + index + 1 }}
          <v-chip
            v-if="pattern.hidden"
            size="small"
            variant="tonal"
          >
            Hidden
          </v-chip>
        </td>
        <td class="font-weight-bold">
          {{ pattern.count.toLocaleString() }}
        </td>
        <td
          class="mono"
          :title="pattern.last_seen"
        >
          {{ formatDateTime(pattern.last_seen) }}
        </td>
        <td
          class="mono muted"
          :title="pattern.first_seen"
        >
          {{ formatDateTime(pattern.first_seen) }}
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
        <td
          class="mono"
          :title="formatHost(pattern.client_ip, pattern.client_description)"
        >
          {{ formatHost(pattern.client_ip, pattern.client_description) }}
        </td>
        <td
          class="mono"
          :title="formatHost(pattern.server_ip, pattern.server_description)"
        >
          {{ formatHost(pattern.server_ip, pattern.server_description) }}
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
            :prepend-icon="pattern.notes ? 'mdi-note-text-outline' : 'mdi-note-plus-outline'"
            variant="text"
            size="small"
            :disabled="disabled"
            :aria-label="`${pattern.notes ? 'Edit' : 'Add'} notes for pattern ${pattern.sample.event_id}`"
            @click="emit('notes', pattern)"
          >
            {{ pattern.notes ? 'Yes' : 'No' }}
          </v-btn>
        </td>
        <td>
          {{ pattern.sando_allowed ? 'Yes' : 'No' }}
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
            :icon="pattern.hidden ? 'mdi-eye-outline' : 'mdi-eye-off-outline'"
            variant="text"
            size="small"
            :disabled="disabled"
            :aria-label="`${pattern.hidden ? 'Restore' : 'Hide'} pattern ${pattern.sample.event_id}`"
            @click="pattern.hidden ? emit('restore', pattern) : emit('hide', pattern)"
          />
        </td>
      </tr>
    </tbody>
  </v-table>
</template>
