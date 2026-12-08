<script setup>
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { confirmation, answerConfirmation } from './confirmation.js'

// 模态框与取消按钮的 DOM 引用
const dialog = ref(null)
const cancelButton = ref(null)

// 网页内的模态框限制焦点范围，默认聚焦取消，避免误按回车确认。
watch(confirmation, async value => {
  await nextTick()
  if (value) {
    dialog.value?.showModal()
    cancelButton.value?.focus() // 默认聚焦取消按钮，防止误触确认
  } else {
    dialog.value?.close()
  }
})

// 组件卸载时按取消处理，避免等待中的 Promise 悬挂
onBeforeUnmount(() => answerConfirmation(false))
</script>

<template>
  <!-- 全局操作确认模态框 -->
  <dialog
    ref="dialog"
    aria-labelledby="confirmation-title"
    aria-describedby="confirmation-message"
    @cancel.prevent="answerConfirmation(false)"
    @close="answerConfirmation(false)"
  >
    <h2 id="confirmation-title">确认操作</h2>
    <p id="confirmation-message">{{ confirmation?.message }}</p>
    <div class="confirmation-actions">
      <button ref="cancelButton" type="button" class="secondary" @click="answerConfirmation(false)">取消操作</button>
      <button type="button" @click="answerConfirmation(true)">确认继续</button>
    </div>
  </dialog>
</template>

<style scoped>
dialog { max-width: min(440px, calc(100vw - 48px)); padding: 24px; border: 1px solid #e3e3e3; border-radius: 3px; color: #253734; box-shadow: 0 16px 64px #0003; }
dialog::backdrop { background: #172e4266; }
h2 { margin-top: 0; font-size: 20px; }
p { white-space: pre-wrap; line-height: 1.7; }
.confirmation-actions { display: flex; justify-content: flex-end; gap: 12px; margin-top: 20px; }
</style>
