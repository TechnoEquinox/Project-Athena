<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Connor Bailey -->

<script setup>
import { onMounted, ref } from 'vue'
import Button from 'primevue/button'
import Column from 'primevue/column'
import DataTable from 'primevue/datatable'
import Message from 'primevue/message'
import Tag from 'primevue/tag'
import { listQueuedEmails } from '../emailApi.js'
import { adminErrorMessage } from '../lib/admin'
import { queueStatus } from '../lib/emailQueue'
import { formatBookingTime } from '../lib/scheduling'

const emails = ref([])
const loading = ref(true)
const error = ref('')

async function load() {
  loading.value = true
  error.value = ''
  try {
    emails.value = await listQueuedEmails()
  } catch (err) {
    error.value = adminErrorMessage(err)
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="toolbar sectop">
    <h4 class="grow">Email queue</h4>
    <Button label="Refresh" size="small" severity="secondary" outlined :loading="loading" @click="load" />
  </div>
  <p class="muted">
    Emails due in the next month, and emails sent or not sent in the past week.
  </p>
  <Message v-if="error" severity="error" :closable="false" class="mb">{{ error }}</Message>

  <DataTable
    :value="emails" data-key="queue_id" :loading="loading" size="small"
    paginator :rows="10" :always-show-paginator="false"
  >
    <Column header="Status">
      <template #body="{ data }"><Tag v-bind="{ value: queueStatus(data).label, severity: queueStatus(data).severity }" /></template>
    </Column>
    <Column field="label" header="Email" />
    <Column header="Client">
      <template #body="{ data }">
        <template v-if="data.client">
          <router-link :to="{ name: 'client', params: { id: data.client.client_id } }">
            {{ data.client.first_name }} {{ data.client.last_name }}
          </router-link>
          <div class="muted">{{ data.client.email || 'No email address' }}</div>
        </template>
        <span v-else class="muted">Removed</span>
      </template>
    </Column>
    <Column header="Send or sent time">
      <template #body="{ data }">{{ formatBookingTime(data.when) }}</template>
    </Column>
    <Column header="Appointment">
      <template #body="{ data }">{{ formatBookingTime(data.appointment_at) }}</template>
    </Column>
    <Column header="Details">
      <template #body="{ data }">{{ data.error || '—' }}</template>
    </Column>
    <template #empty>No emails to show.</template>
  </DataTable>
</template>