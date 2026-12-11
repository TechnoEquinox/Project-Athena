// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 Connor Bailey

/**
 * The only formats the email editor (Quill) will accept. They match the four toolbar buttons.
 *
 * Quill 2.0.3 can export HTML for embeds (video, formula, image) without escaping their values
 * (CVE-2025-15056 / GHSA-v3m3-f69x-jf25), and no patched Quill exists yet. Leaving the embeds out
 * of this list means pasted or stored HTML can never become one of them, so that export path is
 * never reached. The server also cleans every template with an allow-list before it is saved.
 */
export const EMAIL_EDITOR_FORMATS = Object.freeze(['bold', 'italic', 'underline', 'link'])