<script setup lang="ts">
import type { DropEvent } from "@/types/domain";
import { formatDateTime } from "@/services/time";
defineProps<{ event: DropEvent | null }>();
const emit = defineEmits<{ close: [] }>();
</script>

<template>
  <v-dialog
    :model-value="event !== null"
    max-width="780"
    aria-label="Firewall event details"
    @update:model-value="value => { if (!value) emit('close'); }"
  >
    <v-card
      v-if="event"
      variant="flat"
      class="pa-6"
    >
      <div class="d-flex align-center justify-space-between mb-4">
        <h2 class="text-h6">
          Event details
        </h2>
        <v-btn
          icon="mdi-close"
          variant="text"
          aria-label="Close event details"
          @click="emit('close')"
        />
      </div>
      <p class="text-body-2 mb-2">
        <strong>Received (container local):</strong> {{ formatDateTime(event.received_at) }}
      </p>
      <p class="text-body-2 mb-4">
        <strong>Packet timestamp (API local):</strong> {{ formatDateTime(event.timestamp_local) }}
      </p>
      <v-divider class="mb-4" />
      <pre class="details-json mono">{{ JSON.stringify(event, null, 2) }}</pre>
    </v-card>
  </v-dialog>
</template>
