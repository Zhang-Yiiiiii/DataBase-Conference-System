import { readonly, ref } from 'vue'

const pending = ref(null)
let resolveAnswer = null
export const confirmation = readonly(pending)

/** 显示操作说明，等待用户选择；重复点击不会替换正在确认的操作。 */
export function confirmAction(message) {
  if (resolveAnswer) return Promise.resolve(false)
  return new Promise(resolve => {
    resolveAnswer = resolve
    pending.value = { message }
  })
}

/** 返回确认结果，先清理状态，后续业务才会继续执行。 */
export function answerConfirmation(accepted) {
  const resolve = resolveAnswer
  resolveAnswer = null
  pending.value = null
  resolve?.(accepted)
}
