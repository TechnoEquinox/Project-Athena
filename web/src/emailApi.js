// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 Connor Bailey

import { api } from './api'

/** { settings, smtp, queue } */
export const getEmailSettings = () => api.get('/api/admin/email/settings')

export const saveEmailSettings = (settings) => api.put('/api/admin/email/settings', settings)

export async function listQueuedEmails() {
  return (await api.get('/api/admin/email/queue')).emails
}

export async function listEmailTemplates() {
  return (await api.get('/api/admin/email/templates')).templates
}

export async function saveEmailTemplate(kind, { enabled, subject, body_html }) {
  return (await api.put(`/api/admin/email/templates/${kind}`, { enabled, subject, body_html })).template
}

export async function resetEmailTemplate(kind) {
  return (await api.delete(`/api/admin/email/templates/${kind}`)).template
}

/** Sends a sample. Pass subject and body_html to test what is in the editor without saving it. */
export const sendTestEmail = (payload) => api.post('/api/admin/email/test', payload)