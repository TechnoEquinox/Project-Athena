<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Connor Bailey -->

<script setup>
// The red laptop that marks a Laptop ConneCT participant.
defineProps({ size: { type: String, default: '1.25rem' } })
</script>

<template>
  <svg
    class="laptop-flag"
    role="img"
    aria-label="Laptop ConneCT participant"
    :style="{ width: size, height: size }"
    viewBox="0 0 24 24"
    fill="none"
    stroke="#dc2626"
    stroke-width="2"
    stroke-linecap="round"
    stroke-linejoin="round"
  >
    <title>Laptop ConneCT participant</title>
    <rect x="4" y="5" width="16" height="11" rx="1.5" fill="#fee2e2" />
    <path d="M2 19h20" />
  </svg>
</template>

<style scoped>
.laptop-flag { vertical-align: -0.25em; flex: none; }
</style>