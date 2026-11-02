<script setup>
import refreshIcon from '../assets/icons/refresh.svg'

// 刷新图标共用提示和忙碌状态，点击事件沿用各页面原来的处理函数。
defineProps({ label: { type: String, required: true }, busy: Boolean, disabled: Boolean })
</script>

<template>
  <button type="button" class="refresh-button" :title="label" :aria-label="label" :aria-busy="busy" :disabled="disabled || busy">
    <img :src="refreshIcon" class="refresh-icon" alt="" aria-hidden="true" :class="{ spinning: busy }" />
  </button>
</template>

<style scoped>
.refresh-button { display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; width: 32px; height: 32px; padding: 6px; margin: 0; border: 0; border-radius: 3px; color: var(--link); background: transparent; vertical-align: middle; }
.refresh-button:hover { color: var(--accent); background: #f0f1f1; }
.refresh-icon { display: block; width: 18px; height: 18px; opacity: .65; }
.refresh-button:hover .refresh-icon { opacity: 1; }
.spinning { animation: refresh-spin 1s linear infinite; }
@keyframes refresh-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .spinning { animation: none; } }
</style>
