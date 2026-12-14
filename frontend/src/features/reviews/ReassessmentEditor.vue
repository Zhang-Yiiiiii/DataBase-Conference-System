<script setup>
import { formatDateTime } from '../../utils/datetime.js'
import { confirmAction } from '../../components/confirmation.js'
import RefreshButton from '../../components/RefreshButton.vue'
import { ref, watch } from 'vue'
import { getReassessment, saveReassessment } from '../../api/reviews.js'
import { recommendations } from './initialForm.js'

// 组件属性与事件
const props = defineProps({
  taskId: { type: String, required: true },
  disabled: Boolean,
})
const emit = defineEmits(['busy', 'session-expired', 'close', 'updated'])

// 复评记录、表单与交互状态
const state = ref(null)
const etag = ref('')
const form = ref({ recommendation: '', reason: '' })
const busy = ref(false)
const error = ref('')
const notice = ref('')
let started = false

// 复评完整保存，失败保留输入；过期和版本冲突由后端校验。
// save 为 true 时提交表单，为 false 时读取记录和有效期限。
async function run(save = false) {
  if (busy.value || props.disabled) return

  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''

  try {
    const result = save
      ? await saveReassessment(props.taskId, form.value, etag.value)
      : await getReassessment(props.taskId)

    state.value = result.data
    etag.value = result.etag
    form.value = result.data.form ? { ...result.data.form } : { recommendation: '', reason: '' }

    if (save) {
      notice.value = '复评已提交。'
      emit('updated', props.taskId)
    }
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '请求失败，请重试。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 重新加载前确认，避免意外覆盖未保存的复评内容
async function reload() {
  if (await confirmAction('重新加载会覆盖未保存内容，是否继续？')) run()
}

// 收起面板前比对是否有未保存改动
async function close() {
  const baseline = state.value?.form || { recommendation: '', reason: '' }
  if (JSON.stringify(form.value) !== JSON.stringify(baseline) && !await confirmAction('复评尚未保存，确认收起？')) {
    return false
  }
  emit('close')
  return true
}

defineExpose({ close })

// 组件可用后自动加载一次复评数据
watch(() => props.disabled, disabled => {
  if (!disabled && !started) {
    started = true
    run()
  }
}, { immediate: true })
</script>

<template>
  <section class="reassessment" aria-label="复评表">
    <!-- 标题与状态提示 -->
    <div class="refresh-heading">
      <h4>复评建议</h4>
      <RefreshButton label="重新加载" :busy="busy" :disabled="busy || disabled" @click="reload" />
    </div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <template v-if="state">
      <!-- 复评时间窗口与锁定说明 -->
      <p>
        {{ state.submitted_at ? '已提交' : '尚未提交' }}
        · 开始：{{ formatDateTime(state.starts_at) }}
        · 截止：{{ formatDateTime(state.due_at) }}
      </p>
      <p v-if="state.lock_reason">{{ state.lock_reason }}，当前只读。</p>

      <!-- 最终建议与理由表单 -->
      <form @submit.prevent="run(true)">
        <fieldset :disabled="busy || disabled || !state.can_edit">
          <legend>最终建议与理由</legend>
          <label>
            最终建议
            <select v-model="form.recommendation" required>
              <option disabled value="">请选择</option>
              <option v-for="[value, label] in recommendations" :key="value" :value="value">{{ label }}</option>
            </select>
          </label>
          <label>
            维持或调整建议的理由
            <textarea v-model="form.reason" required maxlength="20000" rows="6" />
          </label>
          <p>维持或调整初审建议均需填写理由。</p>
          <button>提交复评</button>
        </fieldset>
      </form>
    </template>
  </section>
</template>

<style scoped>
.reassessment { border: 1px solid #e3e3e3; padding: 16px; margin: 16px 0; border-radius: 3px; }
fieldset { min-width: 0; border: 1px solid #e3e3e3; padding: 12px; }
label { display: block; margin: 12px 0; }
select,textarea { display: block; width: 100%; box-sizing: border-box; padding: 8px; font: inherit; }
</style>
