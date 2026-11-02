<script setup>
import { confirmAction } from '../../components/confirmation.js'
import RefreshButton from '../../components/RefreshButton.vue'
import { ref, watch } from 'vue'
import { getReassessment, saveReassessment } from '../../api/reviews.js'
import { recommendations } from './initialForm.js'
const props = defineProps({ taskId: { type: String, required: true }, disabled: Boolean })
const emit = defineEmits(['busy','session-expired','close','updated'])
const state = ref(null), etag = ref(''), form = ref({ recommendation: '', reason: '' })
const busy = ref(false), error = ref(''), notice = ref('')
let started = false

// 复评完整保存，失败保留输入；过期和版本冲突由后端校验。
// save为true时提交表单，为false时读取记录和有效期限。
async function run(save = false) {
  if (busy.value || props.disabled) return
  busy.value = true; emit('busy',true); error.value = notice.value = ''
  try {
    const result = save ? await saveReassessment(props.taskId,form.value,etag.value) : await getReassessment(props.taskId)
    state.value = result.data; etag.value = result.etag
    form.value = result.data.form ? { ...result.data.form } : { recommendation: '', reason: '' }
    if (save) { notice.value = '复评已提交。'; emit('updated',props.taskId) }
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '请求失败，请重试。'
  } finally { busy.value = false; emit('busy',false) }
}
async function reload() { if (await confirmAction('重新加载会覆盖未保存内容，是否继续？')) run() }
async function close() {
  if (JSON.stringify(form.value) !== JSON.stringify(state.value?.form || { recommendation:'',reason:'' }) && !await confirmAction('复评尚未保存，确认关闭？')) return
  emit('close')
}
watch(() => props.disabled, disabled => { if (!disabled && !started) { started = true; run() } },{ immediate:true })
</script>
<template>
  <section class="reassessment" aria-label="复评表">
    <div class="refresh-heading"><h4>复评建议</h4><RefreshButton label="重新加载" :busy="busy" :disabled="busy || disabled" @click="reload" /></div><p v-if="error" class="form-error" role="alert">{{ error }}</p><p v-if="notice" class="form-notice" role="status">{{ notice }}</p>
    <div class="actions"><button class="secondary" :disabled="busy || disabled" @click="close">关闭复评</button></div>
    <template v-if="state">
      <p>{{ state.submitted_at ? '已提交' : '尚未提交' }} · 开始：{{ new Date(state.starts_at).toLocaleString() }} · 截止：{{ new Date(state.due_at).toLocaleString() }}</p>
      <p v-if="state.lock_reason">{{ state.lock_reason }}，当前只读。</p>
      <form @submit.prevent="run(true)"><fieldset :disabled="busy || disabled || !state.can_edit"><legend>最终建议与理由</legend>
        <label>最终建议<select v-model="form.recommendation" required><option disabled value="">请选择</option><option v-for="[value,label] in recommendations" :key="value" :value="value">{{ label }}</option></select></label>
        <label>维持或调整建议的理由<textarea v-model="form.reason" required maxlength="20000" rows="6" /></label>
        <p>维持或调整初审建议均需填写理由。</p><button>提交复评</button>
      </fieldset></form>
    </template>
  </section>
</template>
<style scoped>
.reassessment { border: 1px solid #e3e3e3; padding: 16px; margin: 16px 0; border-radius: 3px; }
fieldset { min-width: 0; border: 1px solid #e3e3e3; padding: 12px; }
label { display: block; margin: 12px 0; }
select,textarea { display: block; width: 100%; box-sizing: border-box; padding: 8px; font: inherit; }
</style>
