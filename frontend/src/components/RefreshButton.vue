<script setup>
// 刷新图标共用提示和忙碌状态，点击事件沿用各页面原来的处理函数。
defineProps({ label: { type: String, required: true }, busy: Boolean, disabled: Boolean })
</script>

<template>
  <button type="button" class="refresh-button" :title="label" :aria-label="label" :aria-busy="busy" :disabled="disabled || busy">
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" :class="{ spinning: busy }">
      <path d="M20 7v5h-5M4 17v-5h5" />
      <path d="M6.1 6.1A8 8 0 0 1 20 12M4 12a8 8 0 0 0 13.9 5.9" />
    </svg>
  </button>
</template>

<style scoped>
.refresh-button { display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; width: 32px; height: 32px; padding: 6px; margin: 0; border: 0; border-radius: 3px; color: var(--link); background: transparent; vertical-align: middle; }
.refresh-button:hover { color: var(--accent); background: #f0f1f1; }
.spinning { animation: refresh-spin 1s linear infinite; }
@keyframes refresh-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .spinning { animation: none; } }
</style>
