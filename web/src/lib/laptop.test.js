// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 Connor Bailey

import { describe, expect, it } from 'vitest'
import { LAPTOP_QUESTIONS, checkEligibility, eligibleAnswers, emptyAnswers } from './laptop'

describe('Laptop ConneCT eligibility', () => {
  it('asks the four questions, in order', () => {
    expect(LAPTOP_QUESTIONS.map((q) => q.key)).toEqual([
      'age_18', 'library_card', 'assistance_program', 'no_home_device',
    ])
  })

  it('starts with every box unchecked', () => {
    expect(Object.values(emptyAnswers())).toEqual([false, false, false, false])
  })

  it('is eligible only when every box is checked', () => {
    expect(checkEligibility(eligibleAnswers())).toEqual({ eligible: true, unmet: [] })
  })

  it('names each requirement that is not met', () => {
    const result = checkEligibility({ ...eligibleAnswers(), library_card: false, no_home_device: false })
    expect(result.eligible).toBe(false)
    expect(result.unmet).toEqual([LAPTOP_QUESTIONS[1].label, LAPTOP_QUESTIONS[3].label])
  })

  it('is not eligible with nothing checked or nothing answered', () => {
    expect(checkEligibility(emptyAnswers()).unmet).toHaveLength(4)
    expect(checkEligibility(undefined).eligible).toBe(false)
  })
})