<script setup>
import { onBeforeUnmount, ref } from 'vue'
import refreshIcon from '../assets/icons/refresh.svg'

// 刷新图标共用提示和忙碌状态，点击事件沿用各页面原来的处理函数。
defineProps({
  label: { type: String, required: true },
  busy: Boolean,
  disabled: Boolean,
})

// 旋转反馈状态与定时器
const clicked = ref(false)
let rotationTimer

// 点击后至少转一圈，让很快完成的刷新也能看到反馈。
function startRotation() {
  clicked.value = true
  clearTimeout(rotationTimer)
  rotationTimer = setTimeout(() => {
    clicked.value = false
  }, 650) // 与 CSS 旋转动画单圈时长保持一致
}

// 组件卸载时清理定时器
onBeforeUnmount(() => clearTimeout(rotationTimer))
</script>

<template>
  <!-- 通用刷新图标按钮 -->
  <button
    type="button"
    class="refresh-button"
    :title="label"
    :aria-label="label"
    :aria-busy="busy"
    :disabled="disabled || busy"
    @click="startRotation"
  >
    <img
      :src="refreshIcon"
      class="refresh-icon"
      alt=""
      aria-hidden="true"
      :class="{ spinning: busy || clicked }"
    />
  </button>
</template>

<style scoped>
.refresh-button { display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; width: 32px; height: 32px; padding: 6px; margin: 0; border: 0; border-radius: 3px; color: var(--link); background: transparent; vertical-align: middle; }
.refresh-button:hover { color: var(--accent); background: #f0f1f1; }
.refresh-icon { display: block; width: 18px; height: 18px; opacity: .65; }
.refresh-button:hover .refresh-icon { opacity: 1; }
.spinning { animation: refresh-spin .65s linear infinite; }
@keyframes refresh-spin { to { transform: rotate(-360deg); } }
@media (prefers-reduced-motion: reduce) { .spinning { animation: none; } }
</style>
