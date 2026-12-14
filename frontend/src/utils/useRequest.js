import { ref } from 'vue'

/**
 * 统一处理表单请求。父组件通过 disabled 暂停操作，通过 busy 同步请求状态。
 * run 接收具体的异步操作，登录过期交给账号页面处理。
 */
export function useRequest(props, emit) {
  const busy = ref(false)
  const error = ref('')
  const notice = ref('')

  async function run(action) {
    if (busy.value || props.disabled) return
    busy.value = true
    emit('busy', true)
    error.value = ''
    notice.value = ''
    try {
      await action()
    } catch (failure) {
      if (failure.status === 401) emit('session-expired')
      if (failure.code === 'PLATFORM_ADMIN_REQUIRED') emit('permission-denied')
      error.value = failure.message || '请求失败，请重试。'
    } finally {
      busy.value = false
      emit('busy', false)
    }
  }

  return { busy, error, notice, run }
}
