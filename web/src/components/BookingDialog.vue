<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Connor Bailey -->

<script setup>
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import Select from 'primevue/select'
import SelectButton from 'primevue/selectbutton'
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

// Book for someone already in Athena, or just by name for someone who is not a client yet.
const WHO = [{ label: 'Existing client', value: 'existing' }, { label: 'Not a client yet', value: 'new' }]
const who = ref('existing')
const firstName = ref('')
const lastName = ref('')
const isNew = computed(() => !props.client && who.value === 'new')

const picked = ref(null)
const contact = ref(null)
const techId = ref(null)
const locationId = ref(null)
const locations = ref([])
const startsAt = ref(null)
const override = ref(false)
const notes = ref('')
const busy = ref(false)
const error = ref('')

const options = computed(() => props.navigators.map((n) => ({ tech_id: n.tech_id, label: navigatorName(n) })))

watch(visible, (open) => {
  if (!open) return
  picked.value = null
  contact.value = null
  who.value = 'existing'
  firstName.value = ''
  lastName.value = ''
  startsAt.value = null
  override.value = false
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
  () => (isNew.value ? firstName.value.trim() && lastName.value.trim() : picked.value?.client_id) &&
    techId.value && startsAt.value && (!locations.value.length || locationId.value),
)

async function save() {
  busy.value = true
  error.value = ''
  try {
    const body = { starts_at: startsAt.value }
    if (override.value) body.override = true
    if (isNew.value) {
      body.guest_first_name = firstName.value.trim()
      body.guest_last_name = lastName.value.trim()
    } else {
      body.client_id = picked.value.client_id
    }
    if (locationId.value) body.location_id = locationId.value
    if (notes.value.trim()) body.notes = notes.value.trim()
    body.tech_id = techId.value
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
    <div v-if="!client" class="field">
      <SelectButton v-model="who" :options="WHO" option-label="label" option-value="value" :allow-empty="false" aria-label="Who is this for" />
    </div>
    <div v-if="isNew" class="field">
      <label for="book-first">First name</label>
      <InputText id="book-first" v-model="firstName" maxlength="100" autocomplete="off" fluid />
      <label for="book-last">Last name</label>
      <InputText id="book-last" v-model="lastName" maxlength="100" autocomplete="off" fluid />
      <small class="muted">
        No emails are sent until you create their client record, which you can do from the appointment on the
        calendar. The name is erased if they never become a client.
      </small>
    </div>
    <div v-else class="field">
      <label :for="client ? undefined : 'ap-client'">Client</label>
      <strong v-if="client">{{ client.label }}</strong>
      <ClientPicker v-else v-model="picked" @picked="onPicked" />
    </div>
    <dl v-if="contact && !isNew" class="contact">
      <template v-for="row in contact" :key="row.label">
        <dt>{{ row.label }}</dt>
        <dd>{{ row.value }}</dd>
      </template>
    </dl>

    <div class="field">
      <label for="book-tech">Digital Navigator</label>
      <Select
        v-model="techId" input-id="book-tech" :options="options" option-label="label"
        option-value="tech_id" placeholder="Pick a navigator" fluid
      />
    </div>
    <SlotPicker v-model="startsAt" v-model:override="override" :tech-id="techId" :initial-date="initialDate" />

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
      <Button :label="override ? 'Book anyway' : 'Book'" :severity="override ? 'warn' : undefined" :disabled="!ready" :loading="busy" @click="save" />
    </template>
  </Dialog>
</template>

<style scoped>
.field { display: flex; flex-direction: column; gap: 0.35rem; margin-bottom: 1rem; }
.contact { display: grid; grid-template-columns: max-content 1fr; gap: 0.25rem 1rem; margin: 0 0 1rem; }
.contact dt { color: #6b7280; }
.contact dd { margin: 0; }
</style>