// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 Connor Bailey

import { describe, expect, it } from 'vitest'
import { queueStatus } from './emailQueue'

describe('email queue status', () => {
  it('names each state', () => {
    expect(queueStatus({ status: 'pending', attempts: 0 }).label).toBe('Waiting')
    expect(queueStatus({ status: 'sent', attempts: 1 }).label).toBe('Sent')
    expect(queueStatus({ status: 'failed', attempts: 4 }).label).toBe('Failed')
    expect(queueStatus({ status: 'skipped', attempts: 0 }).label).toBe('Not sent')
  })

  it('marks a waiting email that has already failed once', () => {
    expect(queueStatus({ status: 'pending', attempts: 1 }).label).toBe('Retrying')
  })
})