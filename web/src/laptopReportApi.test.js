// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 Connor Bailey

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { downloadLaptopReport } from './clientsApi'
import { saveFile } from './lib/download'

vi.mock('./lib/download', () => ({ saveFile: vi.fn() }))

function reply(status, body, disposition = 'attachment; filename="athena-laptop-connect-2026-12-18.csv"') {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(body),
    blob: () => Promise.resolve('BLOB'),
    headers: { get: () => disposition },
  })
}

let fetchMock
beforeEach(() => {
  fetchMock = vi.fn()
  globalThis.fetch = fetchMock
  saveFile.mockClear()
})

describe('Laptop ConneCT report download', () => {
  it('fetches the report and saves it under the server\'s file name', async () => {
    fetchMock.mockReturnValue(reply(200, null))
    await downloadLaptopReport()
    expect(fetchMock.mock.calls[0][0]).toBe('/api/clients/laptop-report')
    expect(saveFile).toHaveBeenCalledWith('BLOB', 'athena-laptop-connect-2026-12-18.csv')
  })

  it('does not save anything when the server refuses', async () => {
    fetchMock.mockReturnValue(reply(403, { error: 'forbidden' }))
    await expect(downloadLaptopReport()).rejects.toMatchObject({ status: 403 })
    expect(saveFile).not.toHaveBeenCalled()
  })
})