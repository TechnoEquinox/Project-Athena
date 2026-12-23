// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 Connor Bailey

/** The tag shown for a row of the email queue: { label, severity }. */
export function queueStatus({ status, attempts }) {
  if (status === 'sent') return { label: 'Sent', severity: 'success' }
  if (status === 'failed') return { label: 'Failed', severity: 'danger' }
  if (status === 'skipped') return { label: 'Not sent', severity: 'secondary' }
  return attempts > 0 ? { label: 'Retrying', severity: 'warn' } : { label: 'Waiting', severity: 'info' }
}