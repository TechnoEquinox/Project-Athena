<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Connor Bailey -->

<script setup>
import { computed, ref, watch } from 'vue'
import DatePicker from 'primevue/datepicker'
import Message from 'primevue/message'
import Select from 'primevue/select'
import SelectButton from 'primevue/selectbutton'
import { formatYmd, parseYmd } from '../lib/admin'
import { INTERVAL_OPTIONS, MODE_OPTIONS, presetOptions, rangeLabel, resolveRange } from '../lib/dashboard'
import { useDashboard } from '../stores/dashboard'

const store = useDashboard()

const presets = computed(() => (store.today ? presetOptions(store.today, store.fiscalStartMonth) : []))
const pickedPreset = computed(() => (store.preset === 'custom' ? null : store.preset))

// The picker keeps its own value while a range is half-picked, and follows the store otherwise
const picker = ref(null)
watch(
  () => [store.from, store.to],
  ([from, to]) => { picker.value = from && to ? [parseYmd(from), parseYmd(to)] : null },
    { immediate: true },
)

// Start picked, end still to come
const needsEnd = computed(() => Array.isArray(picker.value) && !!picker.value[0] && !picker.value[1])

function onRange(next) {
  const { value, complete } = resolveRange(picker.value, next)
  picker.value = value
  if (complete) store.setCustom(formatYmd(value[0]), formatYmd(value[1]))
}
</script>

<template>
  <div class="dash-controls">
    <div class="ctl">
      <label id="dash-preset-label">Date range</label>
      <Select
        :model-value="pickedPreset"
        :options="presets"
        option-label="label"
        option-value="key"
        placeholder="Custom range"
        aria-labelledby="dash-preset-label"
        @update:model-value="store.setPreset"
      />
    </div>
    <div class="ctl">
      <label for="dash-custom">Custom dates</label>
      <DatePicker
        :model-value="picker"
        input-id="dash-custom"
        selection-mode="range"
        hide-on-range-selection
        show-icon
        :manual-input="false"
        placeholder="Pick a start and end"
        @update:model-value="onRange"
      />
      <small v-if="needsEnd" class="muted" role="status">Start date set. Now pick the end date.</small>
    </div>
    <div class="ctl">
      <label id="dash-interval-label">Group by</label>
      <SelectButton
        :model-value="store.interval"
        :options="INTERVAL_OPTIONS"
        option-label="label"
        option-value="value"
        :allow-empty="false"
        aria-labelledby="dash-interval-label"
        @update:model-value="store.setInterval"
      />
    </div>
    <div class="ctl">
      <label id="dash-mode-label">Breakdown</label>
      <SelectButton
        :model-value="store.mode"
        :options="MODE_OPTIONS"
        option-label="label"
        option-value="value"
        :allow-empty="false"
        aria-labelledby="dash-mode-label"
        @update:model-value="store.setMode"
      />
    </div>
  </div>
  <p v-if="store.from" class="muted">
    Showing {{ rangeLabel(store.from, store.to) }}<span v-if="store.timezone">. Periods follow {{ store.timezone }} time.</span>
  </p>
  <Message v-if="store.rangeError" severity="warn" :closable="false" class="mb">{{ store.rangeError }}</Message>
</template>