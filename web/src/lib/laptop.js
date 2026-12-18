// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 Connor Bailey

// The Laptop ConneCT eligibility questions. The keys are the API's.
export const LAPTOP_QUESTIONS = [
  { key: 'age_18', label: 'Be at least 18 years old' },
  { key: 'library_card', label: 'Have a valid library card from the same municipality as the distributing library' },
  {
    key: 'assistance_program',
    label: 'Participate in a qualifying state or federal assistance program, such as SNAP, CEAP/LIHEAP, Medicare, or HUSKY Health',
  },
  { key: 'no_home_device', label: 'Not have access to a comparable device at home already' },
]

export const emptyAnswers = () => Object.fromEntries(LAPTOP_QUESTIONS.map((q) => [q.key, false]))

/** Eligible only when every box is checked. `unmet` lists the requirements that are not. */
export function checkEligibility(answers) {
  const unmet = LAPTOP_QUESTIONS.filter((q) => answers?.[q.key] !== true).map((q) => q.label)
  return { eligible: unmet.length === 0, unmet }
}

/** The answers the API stores for a participant: all four, all yes. */
export const eligibleAnswers = () => Object.fromEntries(LAPTOP_QUESTIONS.map((q) => [q.key, true]))