<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Connor Bailey -->

<script setup>
import { computed } from 'vue'
import Button from 'primevue/button'
import Card from 'primevue/card'
import Tag from 'primevue/tag'
import { ageText, athenaUpdateSummary, packageRows, updatesSummary } from '../lib/server'

const props = defineProps({
  updates: { type: Object, default: null },
  athenaUpdate: { type: Object, default: null },
  athenaVersion: { type: String, default: '' },
  rebootRequired: { type: Boolean, default: false },
  containersUpdatedAt: { type: Number, default: null },
  busy: { type: Boolean, default: false },
})
defineEmits(['run'])

const summary = computed(() => updatesSummary(props.updates))
const packages = computed(() => packageRows(props.updates))
const athena = computed(() => athenaUpdateSummary(props.athenaUpdate, props.athenaVersion))
</script>

<template>
  <Card>
    <template #title>Updates</template>
    <template #content>
      <h4>Athena</h4>
      <p>
        <Tag :severity="athena.severity" :value="athena.severity === 'success' ? 'OK' : athena.severity === 'warn' ? 'Update' : 'Unknown'" />
        {{ athena.text }}
      </p>
      <!-- Release notes come from the internet, so they are shown as plain text only. -->
      <pre v-if="athena.available && athena.notes" class="joblog">{{ athena.notes }}</pre>
      <div class="sectop btnrow">
        <Button label="Check for an Athena update" severity="secondary" icon="pi pi-refresh" :disabled="busy"
                @click="$emit('run', 'check-athena-update')" />
        <Button label="Install Athena update" icon="pi pi-download" :disabled="busy || !athena.available"
                @click="$emit('run', 'apply-athena-update')" />
      </div>
      <p class="muted">
        Checking contacts GitHub, the website that hosts Athena. Installing takes a backup first, then rebuilds
        Athena, which takes several minutes. Athena will be unavailable for a short time while it restarts.
      </p>

      <h4 class="sectop">Ubuntu</h4>
      <p>
        <Tag :severity="summary.severity" :value="summary.severity === 'success' ? 'OK' : summary.severity === 'warn' ? 'Updates' : 'Unknown'" />
        {{ summary.text }}
      </p>
      <p v-if="rebootRequired" class="muted">A restart of the server is needed to finish earlier updates.</p>
      <ul v-if="packages.shown.length" class="plain pkg">
        <li v-for="p in packages.shown" :key="p.name">{{ p.name }} <span class="muted">{{ p.to }}</span></li>
        <li v-if="packages.hidden" class="muted">…and {{ packages.hidden }} more</li>
      </ul>
      <div class="sectop btnrow">
        <Button label="Check for Ubuntu updates" severity="secondary" icon="pi pi-refresh" :disabled="busy"
                @click="$emit('run', 'check-updates')" />
        <Button label="Install Ubuntu updates" icon="pi pi-download" :disabled="busy || !summary.count"
                @click="$emit('run', 'apply-updates')" />
      </div>
      <p class="muted">
        Installing can take several minutes. Athena keeps running, but may be slow. Some updates ask for a
        server restart afterwards. Back up first if you want to be extra careful.
      </p>
      <h4 class="sectop">Athena's containers</h4>
      <p>
        The database, web server and Python parts of Athena get their security fixes separately from Ubuntu.
        (Last updated: {{ containersUpdatedAt ? ageText(containersUpdatedAt) : 'no record yet' }}).
      </p>
      <div class="sectop btnrow">
        <Button label="Update Athena's containers" icon="pi pi-download" :disabled="busy"
                @click="$emit('run', 'update-containers')" />
      </div>
      <p class="muted">
        Athena takes a backup first, then downloads the newest images and restarts anything
        that changed. Services will be unavailable for a minute or two.
      </p>
    </template>
  </Card>
</template>