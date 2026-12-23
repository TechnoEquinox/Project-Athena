<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Connor Bailey -->

<script setup>
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import MultiSelect from 'primevue/multiselect'
import Select from 'primevue/select'
import { createClient, updateClient } from '../clientsApi'
import LaptopEligibilityDialog from './LaptopEligibilityDialog.vue'
import LaptopFlag from './LaptopFlag.vue'
import {
   MAX_LANGUAGES, buildClientPayload, buildDevicePayload, deviceTypeOptions, emptyClientForm, emptyDeviceForm, fieldErrorFrom, formatPhone, languageOptions,
} from '../lib/forms'

const props = defineProps({
  client: { type: Object, default: null },
  // Names to start a new client's form with (a booking made for someone before they were a client).
  prefill: { type: Object, default: null },
  // A line shown above the form, saying why the client is being added now.
  notice: { type: String, default: '' },
  // When a possible duplicate turns up, let the person pick that existing client instead: it is sent back as `saved`.
  linkable: { type: Boolean, default: false },
})
const visible = defineModel('visible', { type: Boolean, default: false })
const emit = defineEmits(['saved'])

const form = ref(emptyClientForm())
const errors = ref({})
const error = ref('')
const busy = ref(false)
const duplicates = ref([])
const showEligibility = ref(false)
const devices = ref([])

// The eligibility check passed: the client is a Laptop ConneCT participant once a serial number is entered.
function enroll(answers) {
  form.value.laptop_eligibility = answers
  errors.value = {}
}

function removeFromProgram() {
  form.value.laptop_eligibility = null
  form.value.laptop_serial = ''
}

const languages = computed(() => languageOptions(props.client?.languages))

watch(visible, (open) => {
  if (open) {
    form.value = emptyClientForm(props.client)
    if (!props.client && props.prefill) {
      form.value.first_name = props.prefill.first_name ?? ''
      form.value.last_name = props.prefill.last_name ?? ''
    }
    errors.value = {}
    error.value = ''
    duplicates.value = []
    devices.value = []
  }
})

// A possible duplicate is the person we are booking: hand that client back instead of making another record.
function useExisting(match) {
  visible.value = false
    emit('saved', match)
}

const canSave = () =>
  form.value.first_name.trim() && form.value.last_name.trim()
  && (!form.value.laptop_eligibility || form.value.laptop_serial.trim())
  && devices.value.every((d) => d.device_type)

async function save(force = false) {
  error.value = ''
  errors.value = {}
  const payload = buildClientPayload(form.value, props.client)
  if (!props.client && devices.value.length) payload.devices = devices.value.map((d) => buildDevicePayload(d))
  if (props.client && Object.keys(payload).length === 0) {
    visible.value = false
    return
  }
  busy.value = true
  try {
    const saved = props.client
      ? await updateClient(props.client.client_id, payload)
      : await createClient(payload, { force })
    visible.value = false
    emit('saved', saved)
  } catch (err) {
    const field = fieldErrorFrom(err)
    if (err.code === 'possible_duplicate') {
      duplicates.value = err.body.matches ?? []
    } else if (field) {
      errors.value = { [field.field]: field.message }
    } else {
      error.value = err.message
    }
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Dialog
    v-model:visible="visible"
    modal
    :header="client ? 'Edit client' : 'Add client'"
    :style="{ width: '30rem' }"
  >
    <Message v-if="notice && !client" severity="info" :closable="false" class="mb">{{ notice }}</Message>
    <Message v-if="error" severity="error" :closable="false" class="mb">{{ error }}</Message>

    <div v-if="duplicates.length">
      <Message severity="warn" :closable="false" class="mb">
        A client with this name and phone number may already exist:
      </Message>
      <ul class="matches">
        <li v-for="m in duplicates" :key="m.client_id">
          <router-link
            :to="{ name: 'client', params: { id: m.client_id } }"
            @click="visible = false"
          >{{ m.last_name }}, {{ m.first_name }}</router-link>
          <span class="muted"> {{ formatPhone(m.phone) }} {{ m.zipcode }}</span>
          <Button
            v-if="linkable" label="Use this client" size="small" text class="use"
            @click="useExisting(m)"
          />
        </li>
      </ul>
      <div class="row">
        <Button label="Create anyway" severity="warn" :loading="busy" @click="save(true)" />
        <Button label="Go back and edit" text severity="secondary" @click="duplicates = []" />
      </div>
    </div>

    <form v-else class="form" @submit.prevent="save(false)">
      <label for="cf-first">First name</label>
      <InputText id="cf-first" v-model="form.first_name" autocomplete="off" fluid />
      <small v-if="errors.first_name" class="problem">{{ errors.first_name }}</small>

      <label for="cf-last">Last name</label>
      <InputText id="cf-last" v-model="form.last_name" autocomplete="off" fluid />
      <small v-if="errors.last_name" class="problem">{{ errors.last_name }}</small>

      <label for="cf-phone">Phone (optional)</label>
      <InputText id="cf-phone" v-model="form.phone" inputmode="tel" autocomplete="off" fluid />
      <small v-if="errors.phone" class="problem">{{ errors.phone }}</small>

      <label for="cf-email">Email (optional)</label>
      <InputText id="cf-email" v-model="form.email" type="email" autocomplete="off" fluid />
      <small v-if="errors.email" class="problem">{{ errors.email }}</small>

      <label for="cf-zip">ZIP code (optional)</label>
      <InputText id="cf-zip" v-model="form.zipcode" inputmode="numeric" maxlength="10" autocomplete="off" fluid />
      <small v-if="errors.zipcode" class="problem">{{ errors.zipcode }}</small>

      <label id="cf-lang-label">Languages (optional)</label>
        <MultiSelect
            v-model="form.languages"
            :options="languages"
            display="chip"
            filter
            :selection-limit="MAX_LANGUAGES"
            :show-toggle-all="false"
            placeholder="Choose languages"
            aria-labelledby="cf-lang-label"
            fluid
        />
      <small v-if="errors.languages" class="problem">{{ errors.languages }}</small>

      <template v-if="!client">
        <label>Devices (optional)</label>
        <div v-for="(d, i) in devices" :key="i" class="device">
          <Select
            v-model="d.device_type" :options="deviceTypeOptions()" placeholder="Type"
            :aria-label="`Device ${i + 1} type`"
          />
          <InputText
            v-model="d.description" placeholder="Description (optional)" autocomplete="off"
            :aria-label="`Device ${i + 1} description`" fluid
          />
          <Button
            type="button" label="Remove" size="small" text severity="danger" :aria-label="`Remove device ${i + 1}`"
            @click="devices.splice(i, 1)"
          />
        </div>
        <div>
          <Button
            type="button" label="Add device" size="small" severity="secondary" outlined
            :disabled="devices.length >= 10" @click="devices.push(emptyDeviceForm())"
          />
        </div>
        <small v-if="errors.devices || errors.device_type || errors.description" class="problem">
          {{ errors.devices || errors.device_type || errors.description }}
        </small>
      </template>

      <div v-if="!form.laptop_eligibility">
        <Button
          type="button" label="Check Laptop ConneCT Eligibility" icon="pi pi-check-square" severity="secondary"
          outlined @click="showEligibility = true"
        />
      </div>
      <div v-else class="laptop">
        <div class="laptop-head">
          <LaptopFlag />
          <strong>Laptop ConneCT participant</strong>
          <Button type="button" label="Remove" size="small" text severity="danger" @click="removeFromProgram" />
        </div>
        <label for="cf-serial">Laptop serial number</label>
        <InputText id="cf-serial" v-model="form.laptop_serial" autocomplete="off" maxlength="60" fluid />
        <small v-if="errors.laptop_serial" class="problem">{{ errors.laptop_serial }}</small>
        <small v-if="errors.laptop_eligibility" class="problem">{{ errors.laptop_eligibility }}</small>
      </div>

      <div class="row">
        <Button type="submit" :label="client ? 'Save changes' : 'Add client'" :loading="busy" :disabled="!canSave()" />
        <Button type="button" label="Cancel" text severity="secondary" @click="visible = false" />
      </div>
    </form>
  </Dialog>

  <LaptopEligibilityDialog v-model:visible="showEligibility" @eligible="enroll" />
</template>

<style scoped>
.device { display: grid; grid-template-columns: 9rem 1fr auto; gap: 0.4rem; align-items: center; }
.matches { padding-left: 1.1rem; margin: 0 0 1rem; }
.muted { color: #6b7280; font-size: 0.9rem; }
.laptop { border: 1px solid #fecaca; background: #fef2f2; border-radius: 8px; padding: 0.75rem; display: grid; gap: 0.4rem; }
.laptop-head { display: flex; align-items: center; gap: 0.5rem; }
.laptop-head .p-button { margin-left: auto; }
</style>