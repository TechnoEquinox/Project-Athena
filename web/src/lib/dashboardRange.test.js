// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 Connor Bailey

import { describe, expect, it } from 'vitest'
import { resolveRange } from './dashboard'

const d = (day) => new Date(2026, 11, day)

describe('resolveRange', () => {
  it('keeps waiting after the first click', () => {
    expect(resolveRange([d(1), d(31)], [d(10), null])).toEqual({ value: [d(10), null], complete: false })
    expect(resolveRange(null, [d(10), null])).toEqual({ value: [d(10), null], complete: false })
  })

  it('is complete when the picker sends both dates', () => {
    expect(resolveRange([d(10), null], [d(10), d(20)])).toEqual({ value: [d(10), d(20)], complete: true })
  })

  it('accepts a one-day range', () => {
    expect(resolveRange([d(10), null], [d(10), d(10)]).complete).toBe(true)
  })

  it('uses an end date picked before the start as the start, and the first click as the end', () => {
    expect(resolveRange([d(15), null], [d(5), null])).toEqual({ value: [d(5), d(15)], complete: true })
  })

  it('does not swap when no start is waiting for an end', () => {
    expect(resolveRange([d(15), d(20)], [d(5), null])).toEqual({ value: [d(5), null], complete: false })
  })

  it('treats a cleared picker as nothing picked', () => {
    expect(resolveRange([d(10), null], null)).toEqual({ value: null, complete: false })
    expect(resolveRange([d(10), null], [null, null])).toEqual({ value: null, complete: false })
  })
})