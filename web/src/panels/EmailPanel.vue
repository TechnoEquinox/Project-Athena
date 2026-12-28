<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Connor Bailey -->

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import Button from 'primevue/button'
import Editor from 'primevue/editor'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import SelectButton from 'primevue/selectbutton'
import Tag from 'primevue/tag'
import ToggleSwitch from 'primevue/toggleswitch'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import EmailQueueTable from '../components/EmailQueueTable.vue'
import {
  getEmailSettings, listEmailTemplates, resetEmailTemplate, saveEmailSettings, saveEmailTemplate, sendTestEmail,
} from '../emailApi.js'
import { EMAIL_EDITOR_FORMATS } from '../lib/emailEditor'

const loading = ref(true)
const error = ref('')
const notice = ref('')

// ---------- library settings ----------

const smtp = ref({ configured: false })
const queue = ref({ pending: 0, sent: 0, failed: 0, last_failure: null })
const form = reactive({ enabled: false, library_name: '', library_phone: '', library_address: '', reply_to: '' })
const savingSettings = ref(false)

function applySettings(data) {
  smtp.value = data.smtp
  queue.value = data.queue
  Object.assign(form, data.settings)
}

async function saveSettings() {
  error.value = notice.value = ''
  savingSettings.value = true
  try {
    applySettings(await saveEmailSettings({ ...form }))
    notice.value = 'Email settings saved.'
  } catch (err) {
    error.value = adminErrorMessage(err)
  } finally {
    savingSettings.value = false
  }
}

// ---------- the wording of each email ----------

const templates = ref([])
const kind = ref('confirmation')
const drafts = reactive({})      // what is in the editor for each kind, saved or not
const version = ref(0)           // changing this rebuilds the editor with fresh text
let quill = null

const kindOptions = computed(() => templates.value.map((t) => ({ label: t.label, value: t.kind })))
const current = computed(() => templates.value.find((t) => t.kind === kind.value))
const draft = computed(() => drafts[kind.value])
const dirty = computed(() => {
  const t = current.value
  const d = draft.value
  return !!t && !!d && (t.enabled !== d.enabled || t.subject !== d.subject || t.body_html !== d.body_html)
})

function adopt(template) {
  const i = templates.value.findIndex((t) => t.kind === template.kind)
  if (i >= 0) templates.value[i] = template
  drafts[template.kind] = { enabled: template.enabled, subject: template.subject, body_html: template.body_html }
  version.value++
}

function onEditorLoad(event) {
  quill = event.instance
}

/** Put a {placeholder} into the message where the cursor is. */
function insertToken(token) {
  if (!quill) return
  quill.focus()
  const at = quill.getSelection(true)?.index ?? quill.getLength() - 1
  quill.insertText(at, `{${token}}`, 'user')
}

const saving = ref(false)

async function saveTemplate() {
  error.value = notice.value = ''
  saving.value = true
  try {
    adopt(await saveEmailTemplate(kind.value, draft.value))
    notice.value = `${current.value.label} email saved.`
  } catch (err) {
    error.value = adminErrorMessage(err)
  } finally {
    saving.value = false
  }
}

const resetting = ref({ open: false, busy: false, error: '' })

async function confirmReset() {
  resetting.value.busy = true
  resetting.value.error = ''
  try {
    adopt(await resetEmailTemplate(kind.value))
    resetting.value.open = false
    notice.value = `${current.value.label} email is back to the built-in wording.`
  } catch (err) {
    resetting.value.error = adminErrorMessage(err)
  } finally {
    resetting.value.busy = false
  }
}

// ---------- test email ----------

const testTo = ref('')
const testing = ref(false)

async function sendTest() {
  error.value = notice.value = ''
  testing.value = true
  try {
    await sendTestEmail({ kind: kind.value, to: testTo.value.trim(), ...draft.value })
    notice.value = `A test ${current.value.label.toLowerCase()} email was sent to ${testTo.value.trim()}. It uses sample appointment details.`
  } catch (err) {
    error.value = adminErrorMessage(err)
  } finally {
    testing.value = false
  }
}

onMounted(async () => {
  try {
    const [settings, list] = await Promise.all([getEmailSettings(), listEmailTemplates()])
    applySettings(settings)
    templates.value = list
    for (const t of list) drafts[t.kind] = { enabled: t.enabled, subject: t.subject, body_html: t.body_html }
  } catch (err) {
    error.value = adminErrorMessage(err)
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <h3>Email</h3>
  <p class="muted">
    Athena emails clients about their appointments, using the email address saved on the client. It only sends
    email. It never receives any.
  </p>

  <Message v-if="notice" severity="success" :closable="false" class="mb">{{ notice }}</Message>
  <Message v-if="error" severity="error" :closable="false" class="mb">{{ error }}</Message>

  <template v-if="!loading">
    <!-- the mail server, set up on the server itself -->
    <Message v-if="!smtp.configured" severity="warn" :closable="false" class="mb">
      This server has no mail server set up, so no email can be sent. Add the SMTP settings to the server's .env file
      and restart Athena (see the README, "Email").
    </Message>
    <p v-else class="muted">
      Sending through {{ smtp.host }}:{{ smtp.port }} ({{ smtp.security }}) from {{ smtp.from_address }}.
      Waiting to send: {{ queue.pending }}. Sent: {{ queue.sent }}. Failed: {{ queue.failed }}.
    </p>
    <Message v-if="queue.last_failure" severity="warn" :closable="false" class="mb">
      The most recent failure: {{ queue.last_failure }}
    </Message>

    <!-- what email is waiting to go out-->
    <EmailQueueTable />

    <!-- library-wide settings -->
    <h4>Your library</h4>
    <form class="form email-form" @submit.prevent="saveSettings">
      <div class="row">
        <ToggleSwitch v-model="form.enabled" input-id="email-enabled" :disabled="!smtp.configured && !form.enabled" />
        <label for="email-enabled">Send emails to clients</label>
      </div>
      <label for="email-name">Library name</label>
      <InputText id="email-name" v-model="form.library_name" maxlength="200" fluid />
      <label for="email-phone">Phone number clients can call</label>
      <InputText id="email-phone" v-model="form.library_phone" maxlength="200" fluid />
      <label for="email-address">Library address</label>
      <InputText id="email-address" v-model="form.library_address" maxlength="200" fluid />
      <label for="email-reply">Reply-to address (optional)</label>
      <InputText id="email-reply" v-model="form.reply_to" maxlength="200" fluid />
      <p class="muted">
        Emails say they come from your library name. Athena does not read replies, so a reply-to address sends any
        replies to a mailbox your staff do read. These fill the {library_name}, {library_phone} and
        {library_address} placeholders below. The location of each appointment comes from the booking
        itself and fills {appointment_location}.
      </p>
      <div class="row">
        <Button type="submit" label="Save settings" :loading="savingSettings" />
      </div>
    </form>

    <!-- the wording of each email -->
    <h4 class="sectop">What each email says</h4>
    <SelectButton v-model="kind" :options="kindOptions" option-label="label" option-value="value" :allow-empty="false" class="mb" />

    <div v-if="current && draft" class="email-form">
      <p class="muted">
        {{ current.when }}
        <Tag :value="current.is_default ? 'Built-in wording' : 'Customized'" :severity="current.is_default ? 'secondary' : 'info'" />
        <Tag v-if="dirty" value="Unsaved changes" severity="warn" />
      </p>
      <div class="row mb">
        <ToggleSwitch v-model="draft.enabled" input-id="email-kind-enabled" />
        <label for="email-kind-enabled">Send this email</label>
      </div>

      <div class="form">
        <label for="email-subject">Subject</label>
        <InputText id="email-subject" v-model="draft.subject" maxlength="200" fluid />
        <label>Message</label>
        <Editor
          :key="`${kind}-${version}`" v-model="draft.body_html" :formats="EMAIL_EDITOR_FORMATS"
          editor-style="height: 16rem" @load="onEditorLoad"
        >
          <template #toolbar>
            <span class="ql-formats">
              <button type="button" class="ql-bold" aria-label="Bold"></button>
              <button type="button" class="ql-italic" aria-label="Italic"></button>
              <button type="button" class="ql-underline" aria-label="Underline"></button>
              <button type="button" class="ql-link" aria-label="Link"></button>
            </span>
          </template>
        </Editor>
      </div>

      <p class="muted">
        Click a placeholder to put it in the message where your cursor is. You can also type it in the subject.
        Each one is replaced with the real details when the email is sent.
      </p>
      <div class="row chips">
        <Button
          v-for="p in current.placeholders" :key="p.token" :label="`{${p.token}}`" :title="p.description"
          size="small" severity="secondary" outlined type="button" @click="insertToken(p.token)"
        />
      </div>

      <div class="row sectop">
        <Button label="Save this email" :loading="saving" :disabled="!dirty" @click="saveTemplate" />
        <Button
          label="Back to built-in wording" text severity="secondary" :disabled="current.is_default && !dirty"
          @click="resetting = { open: true, busy: false, error: '' }"
        />
      </div>

      <!-- test -->
      <h4 class="sectop">Send a test</h4>
      <p class="muted">
        Sends this email, exactly as it is in the editor now (saved or not), to any address, with made-up appointment
        details. Use it to check how it looks and that the mail server works.
      </p>
      <form class="row" @submit.prevent="sendTest">
        <InputText v-model="testTo" type="email" placeholder="you@example.org" aria-label="Send the test to" />
        <Button type="submit" label="Send test email" :loading="testing" :disabled="!testTo.trim() || !smtp.configured" />
      </form>
    </div>
  </template>

  <ConfirmDialog
    v-model:visible="resetting.open"
    title="Go back to the built-in wording?"
    message="Your customized subject and message for this email will be replaced with the built-in ones."
    confirm-label="Go back"
    :busy="resetting.busy"
    :error="resetting.error"
    @confirm="confirmReset"
  />
</template>

<style scoped>
.email-form { max-width: 44rem; }
.chips { flex-wrap: wrap; }
</style>