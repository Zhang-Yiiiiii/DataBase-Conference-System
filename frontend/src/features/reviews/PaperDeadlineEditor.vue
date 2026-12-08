<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { computed, ref, watch } from 'vue'
import { confirmAction } from '../../components/confirmation.js'
import { getPaperDeadlines, savePaperDeadlines, extendReviewTask } from '../../api/reviews.js'
import { toBeijingInput, fromBeijingInput } from '../conferences/timeline.js'

// 组件属性与事件
const props = defineProps({
  conferenceId: { type: String, required: true },
  paperId: { type: String, required: true },
  disabled: Boolean,
})
const emit = defineEmits(['busy', 'session-expired', 'updated'])

// 期限配置、表单输入与交互状态
const state = ref(null)
const form = ref({})
const etag = ref('')
const taskId = ref('')
const extension = ref('')
const busy = ref(false)
const stale = ref(false) // 发生版本冲突时禁止直接覆盖，需先刷新
const error = ref('')
const notice = ref('')
let started = false

// 支持单篇例外调整的四个后续时间节点
const fields = [
  ['rebuttal_due_at', '作者回复截止'],
  ['reassessment_due_at', '复评截止'],
  ['decision_publish_at', '结果发布时间'],
  ['final_due_at', '定稿截止'],
]

// 当前选中的补交任务与可补交的任务列表（已发布且尚未提交初审）
const selectedTask = computed(() => state.value?.tasks.find(task => task.id === taskId.value))
const eligibleTasks = computed(() => state.value?.tasks.filter(task => task.published_at && !task.submitted_at) || [])

// 计算本次提交后各阶段预计生效的时间
const proposed = computed(() => Object.fromEntries(fields.map(([field]) => [
  field,
  fromBeijingInput(form.value[`special_${field}`], state.value?.overrides[`special_${field}`]) || state.value?.defaults[field],
])))

// 请求失败保留输入，版本冲突后先重新加载，再决定如何修改。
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
    if (failure.code === 'DEADLINES_CONFLICT') stale.value = true
    error.value = failure.message || '请求失败，请刷新核对当前配置。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 将服务端返回的期限配置同步到表单并重置临时状态
function apply(result) {
  state.value = result.data
  etag.value = result.etag
  form.value = Object.fromEntries(
    fields.map(([field]) => [`special_${field}`, toBeijingInput(result.data.overrides[`special_${field}`])]),
  )
  taskId.value = ''
  extension.value = ''
  stale.value = false
}

// 加载论文当前的补交与单篇例外期限
async function load(confirm = false) {
  if (confirm && !await confirmAction('重新加载会覆盖尚未保存的期限，是否继续？')) return
  return run(async () => apply(await getPaperDeadlines(props.conferenceId, props.paperId)))
}

// 四项单篇例外值和所选任务的补交截止一起提交，由后端完成整条时间线校验。
async function save() {
  const summary = fields.map(([field, label]) => `${label}：${formatTime(proposed.value[field])}`).join('\n')
  const extensionLine = taskId.value ? `补交截止：${extension.value.replace('T', ' ')}（北京时间）\n` : ''
  if (!await confirmAction(`确认保存${taskId.value ? '补交及后续' : '单篇'}期限？\n${extensionLine}${summary}`)) return

  return run(async () => {
    const data = Object.fromEntries(
      fields.map(([field]) => [
        `special_${field}`,
        fromBeijingInput(form.value[`special_${field}`], state.value.overrides[`special_${field}`]),
      ]),
    )
    const result = taskId.value
      ? await extendReviewTask(props.conferenceId, taskId.value, { ...data, initial_review_due_at: fromBeijingInput(extension.value) }, etag.value)
      : await savePaperDeadlines(props.conferenceId, props.paperId, data, etag.value)

    apply(result)
    notice.value = '期限已保存。'
    emit('updated')
  })
}

// 将时间值格式化为北京时间展示文本
function formatTime(value) {
  return value ? `${toBeijingInput(value).replace('T', ' ')}（北京时间）` : '未设置'
}

// 组件可用后自动加载一次期限配置
watch(() => props.disabled, disabled => {
  if (!disabled && !started) {
    started = true
    load()
  }
}, { immediate: true })
</script>

<template>
  <section class="deadline-editor" aria-label="补交与单篇例外期限" :aria-busy="busy">
    <!-- 标题与状态提示 -->
    <div class="refresh-heading">
      <h4>补交与单篇例外期限</h4>
      <RefreshButton label="重新加载期限" :busy="busy" :disabled="busy || disabled" @click="load(true)" />
    </div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <template v-if="state">
      <!-- 时区说明与任务初审状态列表 -->
      <p>以下输入均为北京时间，例外值留空表示沿用会议默认时间。</p>
      <p v-if="state.stopped">论文已停止评审，期限只读。</p>
      <p v-else-if="!state.can_edit_review">录用结果已发布，评审期限已锁定，定稿截止可以单独延长。</p>

      <ul>
        <li v-for="task in state.tasks" :key="task.id">
          {{ task.anonymous_code }} · {{ task.reviewer_name || '未填写姓名' }}
          · {{ task.submitted_at ? '已提交初审' : task.published_at ? '未提交初审' : '任务未发布' }}
          · 当前初审截止 {{ formatTime(task.effective_due_at) }}
        </li>
      </ul>

      <!-- 期限调整表单 -->
      <form @submit.prevent="save">
        <fieldset :disabled="busy || disabled || stale || !state.can_edit_final">
          <legend>本次调整</legend>

          <label>
            补交任务（不选则只调整后续期限）
            <select v-model="taskId" :disabled="!state.can_edit_review" @change="extension = ''">
              <option value="">只调整单篇期限</option>
              <option v-for="task in eligibleTasks" :key="task.id" :value="task.id">
                {{ task.anonymous_code }} · {{ task.reviewer_name || '未填写姓名' }}
              </option>
            </select>
          </label>

          <label v-if="taskId">
            补交截止
            <input v-model="extension" type="datetime-local" step="1" required />
            <small>须晚于当前时间和原截止：{{ formatTime(selectedTask?.effective_due_at) }}</small>
          </label>

          <label v-for="[field, label] in fields" :key="field">
            {{ label }}例外值
            <input
              v-model="form[`special_${field}`]"
              type="datetime-local"
              step="1"
              :disabled="field !== 'final_due_at' && !state.can_edit_review"
            />
            <small>会议默认：{{ formatTime(state.defaults[field]) }}</small>
          </label>

          <p>作者回复至少留48小时，复评至少留24小时；结果发布不早于复评截止，定稿截止晚于结果发布。</p>

          <!-- 当前生效与保存后生效时间对照表 -->
          <div class="table-scroll" tabindex="0" role="region" aria-label="数据表格">
            <table>
              <thead>
                <tr>
                  <th>阶段</th>
                  <th>当前生效</th>
                  <th>保存后生效</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="[field, label] in fields" :key="field">
                  <td>{{ label }}</td>
                  <td>{{ formatTime(state.effective[field]) }}</td>
                  <td>{{ formatTime(proposed[field]) }}</td>
                </tr>
              </tbody>
            </table>
          </div>

          <button>{{ taskId ? '保存补交及后续期限' : '保存单篇期限' }}</button>
        </fieldset>
      </form>
    </template>
  </section>
</template>

<style scoped>
.deadline-editor { border: 1px solid #e3e3e3; padding: 16px; border-radius: 3px; margin: 16px 0; }
fieldset { min-width: 0; border: 1px solid #e3e3e3; padding: 14px; }
label { display: block; margin: 12px 0; }
input, select { display: block; box-sizing: border-box; width: 100%; padding: 8px; margin-top: 6px; font: inherit; }
small { display: block; color: #687177; margin-top: 4px; }
.table-scroll { overflow-x: auto; margin: 12px 0; }
table { width: 100%; border-collapse: collapse; }
td, th { border: 1px solid #e3e3e3; padding: 8px; text-align: left; }
</style>
