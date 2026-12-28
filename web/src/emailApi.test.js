// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 Connor Bailey

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { setCsrf } from './api'
import {
  getEmailSettings, listEmailTemplates, listQueuedEmails, resetEmailTemplate, saveEmailSettings, saveEmailTemplate, sendTestEmail,
} from './emailApi'

function reply(status, body) {
  return Promise.resolve({ ok: status >= 200 && status < 300, status, json: () => Promise.resolve(body) })
}

let fetchMock
beforeEach(() => {
  fetchMock = vi.fn()
  globalThis.fetch = fetchMock
  setCsrf('tok')
})

const url = () => fetchMock.mock.calls[0][0]
const options = () => fetchMock.mock.calls[0][1]

describe('email API', () => {
  it('loads the settings', async () => {
    fetchMock.mockReturnValue(reply(200, { settings: { enabled: false }, smtp: {}, queue: {} }))
    expect((await getEmailSettings()).settings.enabled).toBe(false)
    expect(url()).toBe('/api/admin/email/settings')
  })

  it('saves the settings', async () => {
    fetchMock.mockReturnValue(reply(200, { settings: {} }))
    await saveEmailSettings({ enabled: true, library_name: 'Library' })
    expect(options().method).toBe('PUT')
    expect(JSON.parse(options().body)).toEqual({ enabled: true, library_name: 'Library' })
  })

  it('lists the queued emails', async () => {
    fetchMock.mockReturnValue(reply(200, { emails: [{ queue_id: 3 }] }))
    expect(await listQueuedEmails()).toEqual([{ queue_id: 3 }])
    expect(url()).toBe('/api/admin/email/queue')
  })

  it('lists the templates', async () => {
    fetchMock.mockReturnValue(reply(200, { templates: [{ kind: 'reminder' }] }))
    expect(await listEmailTemplates()).toEqual([{ kind: 'reminder' }])
  })

  it('saves only the editable fields of a template', async () => {
    fetchMock.mockReturnValue(reply(200, { template: { kind: 'reminder' } }))
    await saveEmailTemplate('reminder', { enabled: true, subject: 'S', body_html: '<p>B</p>', label: 'ignored' })
    expect(url()).toBe('/api/admin/email/templates/reminder')
    expect(JSON.parse(options().body)).toEqual({ enabled: true, subject: 'S', body_html: '<p>B</p>' })
  })

  it('resets a template', async () => {
    fetchMock.mockReturnValue(reply(200, { template: { kind: 'reminder', is_default: true } }))
    expect((await resetEmailTemplate('reminder')).is_default).toBe(true)
    expect(options().method).toBe('DELETE')
  })

  it('sends a test email', async () => {
    fetchMock.mockReturnValue(reply(200, { status: 'ok' }))
    await sendTestEmail({ kind: 'reminder', to: 'a@b.co' })
    expect(url()).toBe('/api/admin/email/test')
    expect(options().method).toBe('POST')
  })

  it('passes along a mail server problem', async () => {
    fetchMock.mockReturnValue(reply(502, { error: 'send_failed', message: 'Could not reach the mail server' }))
    await expect(sendTestEmail({ kind: 'reminder', to: 'a@b.co' })).rejects.toThrow('Could not reach the mail server')
  })
})