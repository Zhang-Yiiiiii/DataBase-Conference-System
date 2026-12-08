<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { confirmAction } from '../../components/confirmation.js'
import { computed, ref, watch } from 'vue'
import { getInitialReview, saveInitialReview } from '../../api/reviews.js'
import { reviewDimensions, recommendations, rejectionReasons, reviewStatusLabels } from './initialForm.js'

// 组件属性与事件
const props = defineProps({
  taskId: { type: String, required: true },
  disabled: Boolean,
})
const emit = defineEmits(['busy', 'session-expired', 'updated', 'close'])

// 初审数据、表单与交互状态
const state = ref(null)
const form = ref(null)
const etag = ref('')
const busy = ref(false)
const error = ref('')
const notice = ref('')
let started = false

// 仅当录用建议为拒绝类选项时展示拒绝原因勾选项
const rejected = computed(() => ['weak_reject', 'reject', 'strong_reject'].includes(form.value?.recommendation))

// 统一执行请求并同步忙碌状态；失败保留输入，版本冲突时由用户决定是否重新加载。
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
    error.value = failure.message || '请求失败，请重试。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 将服务端返回的初审记录与版本标识同步到本地表单
function apply(result) {
  state.value = result.data
  form.value = { ...result.data.form }
  etag.value = result.etag
}

// 读取初审内容；手动重新加载前提示未保存改动会被覆盖
async function load(confirm = false) {
  if (confirm && !await confirmAction('重新加载会覆盖尚未保存的内容，是否继续？')) return
  return run(async () => {
    apply(await getInitialReview(props.taskId))
  })
}

// 暂存或正式提交初审；正式提交发送完整表单，后端再次检查必填项、截止时间和版本。
async function save(submit = false) {
  if (submit && !await confirmAction('确认正式提交初审？初审截止前仍可修改完整意见。')) return
  return run(async () => {
    apply(await saveInitialReview(props.taskId, form.value, etag.value, submit))
    notice.value = state.value.status === 'submitted' ? '初审意见已提交。' : '初审已暂存。'
    emit('updated', { taskId: props.taskId, status: state.value.status })
  })
}

// 切换为非拒绝建议时清空已勾选的拒绝原因
function changeRecommendation() {
  if (!rejected.value) {
    for (const [key] of rejectionReasons) {
      form.value[key] = false
    }
  }
}

// 收起面板前比对未保存改动
async function close() {
  if (
    form.value &&
    JSON.stringify(form.value) !== JSON.stringify(state.value.form) &&
    !await confirmAction('初审内容尚未保存，确认收起？')
  ) {
    return false
  }
  emit('close')
  return true
}

defineExpose({ close })

// 组件可用后自动加载初审表
watch(() => props.disabled, disabled => {
  if (!disabled && !started) {
    started = true
    load()
  }
}, { immediate: true })
</script>

<template>
  <section class="initial-editor" aria-label="初审表" :aria-busy="busy">
    <!-- 标题与状态提示 -->
    <div class="refresh-heading">
      <h4>初审评价表</h4>
      <RefreshButton label="重新加载" :busy="busy" :disabled="busy || disabled" @click="load(true)" />
    </div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <template v-if="state && form">
      <!-- 当前状态与截止时间说明 -->
      <p>状态：{{ reviewStatusLabels[state.status] }} · 截止：{{ new Date(state.due_at).toLocaleString() }}</p>
      <p v-if="state.lock_reason">{{ state.lock_reason }}，当前只可查看。</p>
      <p v-else>正式提交须填写全部评价和详细意见；未完成可先暂存。</p>

      <!-- 初审评价表单 -->
      <form @submit.prevent="save(true)">
        <fieldset :disabled="busy || disabled || !state.can_edit">
          <legend>评价与建议</legend>

          <!-- 各维度评分与录用建议 -->
          <div class="review-grid">
            <label v-for="[key, title, options] in reviewDimensions" :key="key" class="dimension">
              {{ title }}
              <select v-model="form[key]">
                <option :value="null">请选择</option>
                <option v-for="(option, index) in options" :key="index" :value="index + 1">{{ option }}</option>
              </select>
            </label>
            <label class="dimension">
              录用建议
              <select v-model="form.recommendation" @change="changeRecommendation">
                <option :value="null">请选择</option>
                <option v-for="[value, label] in recommendations" :key="value" :value="value">{{ label }}</option>
              </select>
            </label>
          </div>

          <!-- 拒绝原因勾选项 -->
          <fieldset v-if="rejected">
            <legend>拒绝原因（至少一项）</legend>
            <label v-for="[key, label] in rejectionReasons" :key="key" class="reason">
              <input v-model="form[key]" type="checkbox" />{{ label }}
            </label>
          </fieldset>

          <!-- 详细意见与操作按钮 -->
          <label class="dimension">
            详细意见
            <textarea v-model="form.comments" rows="8" maxlength="20000" />
          </label>
          <small>{{ form.comments?.length || 0 }} / 20000 字符</small>
          <div class="actions">
            <button type="button" class="secondary" @click="save(false)">
              {{ state.status === 'submitted' ? '保存修改' : '暂存' }}
            </button>
            <button type="submit">{{ state.status === 'submitted' ? '提交修改' : '正式提交' }}</button>
          </div>
        </fieldset>
      </form>
    </template>
  </section>
</template>

<style scoped>
.initial-editor { border: 1px solid #e3e3e3; border-radius: 3px; padding: 16px; margin: 16px 0; }
fieldset { min-width: 0; border: 1px solid #e3e3e3; padding: 14px; border-radius: 6px; }
.dimension { display: block; margin: 14px 0; }
select, textarea { display: block; width: 100%; box-sizing: border-box; margin-top: 6px; padding: 8px; font: inherit; }
.reason { display: flex; align-items: center; gap: 8px; margin: 8px 0; }
.reason input { width: auto; }
</style>
