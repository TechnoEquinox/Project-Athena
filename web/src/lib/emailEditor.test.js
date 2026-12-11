// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 Connor Bailey

import { describe, expect, it } from 'vitest'
import { EMAIL_EDITOR_FORMATS } from './emailEditor'

describe('email editor formats', () => {
  it('allows exactly what the toolbar offers', () => {
    expect([...EMAIL_EDITOR_FORMATS].sort()).toEqual(['bold', 'italic', 'link', 'underline'])
  })

  it('never allows the embeds behind the Quill HTML export XSS', () => {
    for (const embed of ['video', 'formula', 'image', 'script', 'code-block']) {
      expect(EMAIL_EDITOR_FORMATS).not.toContain(embed)
    }
  })
})