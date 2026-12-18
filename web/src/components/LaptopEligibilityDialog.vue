<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Connor Bailey -->

<script setup>
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import Dialog from 'primevue/dialog'
import Message from 'primevue/message'
import { LAPTOP_QUESTIONS, checkEligibility, emptyAnswers, eligibleAnswers } from '../lib/laptop'

const visible = defineModel('visible', { type: Boolean, default: false })
// Sent when the person continues after a client is found eligible. Nothing is sent for a client who is not.
const emit = defineEmits(['eligible'])

const answers = ref(emptyAnswers())
const result = ref(null)   // null until Verify is pressed, then the outcome of the check

const unmet = computed(() => result.value?.unmet ?? [])

watch(visible, (open) => {
  if (open) {
    answers.value = emptyAnswers()
    result.value = null
  }
})

function verify() {
  result.value = checkEligibility(answers.value)
}

function done() {
  visible.value = false
  emit('eligible', eligibleAnswers())
}
</script>

<template>
  <Dialog v-model:visible="visible" modal header="Laptop ConneCT eligibility" :style="{ width: '34rem' }">
    <template v-if="!result">
      <p class="intro">The client must meet every requirement to take part. Check each one that is true:</p>
      <div v-for="q in LAPTOP_QUESTIONS" :key="q.key" class="question">
        <Checkbox v-model="answers[q.key]" :input-id="`le-${q.key}`" binary />
        <label :for="`le-${q.key}`">{{ q.label }}</label>
      </div>
      <div class="row footer">
        <Button label="Verify" @click="verify" />
        <Button label="Cancel" text severity="secondary" @click="visible = false" />
      </div>
    </template>

    <template v-else-if="result.eligible">
      <Message severity="success" :closable="false" class="mb">Client is eligible to participate</Message>
      <p class="muted">Continue to enter the laptop's serial number.</p>
      <div class="row footer">
        <Button label="Continue" @click="done" />
        <Button label="Cancel" text severity="secondary" @click="visible = false" />
      </div>
    </template>

    <template v-else>
      <Message severity="warn" :closable="false" class="mb">Client is not eligible to participate</Message>
      <p>These requirements are not met:</p>
      <ul>
        <li v-for="item in unmet" :key="item">{{ item }}</li>
      </ul>
      <div class="row footer">
        <Button label="Review answers" severity="secondary" @click="result = null" />
        <Button label="Close" text severity="secondary" @click="visible = false" />
      </div>
    </template>
  </Dialog>
</template>

<style scoped>
.intro { margin-top: 0; }
.question { display: flex; gap: 0.75rem; align-items: flex-start; margin-bottom: 0.9rem; }
.question label { cursor: pointer; line-height: 1.35; }
.footer { margin-top: 1.25rem; }
</style>