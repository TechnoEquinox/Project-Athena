<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Connor Bailey -->

<script setup>
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import Message from 'primevue/message'
import Select from 'primevue/select'
import Textarea from 'primevue/textarea'
import ClientPicker from './ClientPicker.vue'
import SlotPicker from './SlotPicker.vue'
import { getClient } from '../clientsApi'
import { createBooking } from '../schedulingApi'
import { contactRows, navigatorName, schedulingErrorMessage } from '../lib/scheduling'
import { listLocations } from '../locationsApi'
import { useAuth } from '../stores/auth'

const props = defineProps({
  navigators: { type: Array, default: () => [] },
  initialDate: { type: Date, default: null },
  initialTechId: { type: Number, default: null },
  client: { type: Object, default: null },
})
const emit = defineEmits(['saved'])
const visible = defineModel('visible', { type: Boolean, default: false })

const auth = useAuth()
const isNavigator = computed(() => auth.user?.role === 'navigator')

const picked = ref(null)
const contact = ref(null)
const techId = ref(null)
const locationId = ref(null)
const locations = ref([])
const startsAt = ref(null)
const notes = ref('')
const busy = ref(false)
const error = ref('')

const options = computed(() => props.navigators.map((n) => ({ tech_id: n.tech_id, label: navigatorName(n) })))

watch(visible, (open) => {
  if (!open) return
  picked.value = null
  contact.value = null
  startsAt.value = null
  locationId.value = null
  notes.value = ''
  error.value = ''
  techId.value = isNavigator.value ? auth.user.tech_id : props.initialTechId
  if (props.client) {
    picked.value = props.client
    onPicked(props.client)
  }
  loadLocations()
})

// The locations an admin has set up under Admin > Locations
async function loadLocations() {
  try {
    locations.value = await listLocations()
    if (locations.value.length === 1) locationId.value = locations.value[0].locationId
  } catch (err) {
    error.value = schedulingErrorMessage(err)
  }
}

// Pull the client's email, phone and language as soon as they are picked.
async function onPicked(item) {
  contact.value = null
  try {
    contact.value = contactRows(await getClient(item.client_id))
  } catch (err) {
    error.value = schedulingErrorMessage(err)
  }
}

// A location is needed whenever the library has set any up; with none to pick from, the booking goes ahead without one.
const ready = computed(
  () => picked.value?.client_id && techId.value && startsAt.value && (!locations.value.length || locationId.value),
)

async function save() {
  busy.value = true
  error.value = ''
  try {
    const body = { client_id: picked.value.client_id, starts_at: startsAt.value }
    if (locationId.value) body.location_id = locationId.value
    if (notes.value.trim()) body.notes = notes.value.trim()
    if (!isNavigator.value) body.tech_id = techId.value
    await createBooking(body)
    visible.value = false
    emit('saved')
  } catch (err) {
    error.value = schedulingErrorMessage(err)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Dialog v-model:visible="visible" modal header="Book an appointment" :style="{ width: '30rem' }">
    <div class="field">
      <label :for="client ? undefined : 'ap-client'">Client</label>
      <strong v-if="client">{{ client.label }}</strong>
      <template v-else>
        <ClientPicker v-model="picked" @picked="onPicked" />
        <small class="muted">Only existing clients can book an appointment.</small>
      </template>
    </div>
    <dl v-if="contact" class="contact">
      <template v-for="row in contact" :key="row.label">
        <dt>{{ row.label }}</dt>
        <dd>{{ row.value }}</dd>
      </template>
    </dl>

    <div v-if="!isNavigator" class="field">
      <label for="book-tech">Digital Navigator</label>
      <Select
        v-model="techId" input-id="book-tech" :options="options" option-label="label"
        option-value="tech_id" placeholder="Pick a navigator" fluid
      />
    </div>
    <SlotPicker v-model="startsAt" :tech-id="techId" :initial-date="initialDate" />

    <div class="field">
      <label for="book-location">Location</label>
      <Select
        v-model="locationId" input-id="book-location" :options="locations" option-label="name"
        option-value="location_id" placeholder="Pick a location" :disabled="!locations.length" fluid
      />
      <small v-if="!locations.length" class="muted">
        No locations are set up yet. An admin must set this up under Admin > Locations.
      </small>
    </div>

    <div class="field">
      <label for="book-notes">Notes (optional)</label>
      <Textarea id="book-notes" v-model="notes" rows="3" maxlength="5000" fluid />
    </div>
    <Message v-if="error" severity="error" :closable="false">{{ error }}</Message>

    <template #footer>
      <Button label="Cancel" text severity="secondary" :disabled="busy" @click="visible = false" />
      <Button label="Book" :disabled="!ready" :loading="busy" @click="save" />
    </template>
  </Dialog>
</template>

<style scoped>
.field { display: flex; flex-direction: column; gap: 0.35rem; margin-bottom: 1rem; }
.contact { display: grid; grid-template-columns: max-content 1fr; gap: 0.25rem 1rem; margin: 0 0 1rem; }
.contact dt { color: #6b7280; }
.contact dd { margin: 0; }
</style>