<script setup>
import { ref, watch, computed } from 'vue'
import RefreshButton from '../../components/RefreshButton.vue'
import { confirmAction } from '../../components/confirmation.js'
import { getFinal, submitFinal, checkFinal } from '../../api/finals.js'
import { fromBeijingInput } from '../conferences/timeline.js'
import PaperFiles from './PaperFiles.vue'

// 组件属性与事件
const props = defineProps({
  paperId: { type: String, required: true },
  conferenceId: { type: String, default: '' }, // 非空时表示管理员检查视角
  disabled: Boolean,
})

const emit = defineEmits(['busy', 'session-expired'])

// 定稿状态与表单数据
const state = ref(null)
const form = ref({})
const body = ref(null)
const attachments = ref([])
const checkForm = ref({ result: 'pass', comment: '', revisionDue: '' })

// 界面交互与反馈状态
const busy = ref(false)
const uploading = ref(false)
const error = ref('')
const notice = ref('')
let started = false // 确保首次解除禁用后只自动加载一次

const blocked = computed(() => busy.value || uploading.value || props.disabled)

// 状态文案与可编辑文本字段配置
const labels = {
  not_submitted: '尚未提交',
  pending: '待检查',
  returned: '退回修改',
  passed: '检查通过',
}

const textFields = [
  ['title_zh', '中文标题', 500],
  ['title_en', '英文标题', 500],
  ['abstract_zh', '中文摘要', 10000],
  ['abstract_en', '英文摘要', 10000],
]

// 同步服务端返回的定稿快照到表单状态
function apply(data) {
  state.value = data
  form.value = { ...data.content }
  body.value = data.body_file
  attachments.value = [...data.attachments]
  checkForm.value = { result: 'pass', comment: '', revisionDue: '' }
}

/** action为read、submit或check；成功后同步锁定状态，失败保留当前输入。 */
async function run(action = 'read') {
  if (blocked.value) return
  if (action === 'submit' && !await confirmAction('正式提交后内容将锁定，只有管理员退回后才能修改。确认提交？')) return
  if (action === 'check' && !await confirmAction(`确认${checkForm.value.result === 'pass' ? '通过' : '退回'}当前定稿？`)) return

  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''

  try {
    let data
    if (action === 'submit') {
      data = await submitFinal(props.paperId, {
        ...form.value,
        body_file_id: body.value?.id,
        attachment_file_ids: attachments.value.map(file => file.id),
        expected_version: state.value.content_version,
      })
    } else if (action === 'check') {
      data = await checkFinal(props.conferenceId, props.paperId, {
        expected_version: state.value.content_version,
        result: checkForm.value.result,
        comment: checkForm.value.comment.trim() || null,
        special_revision_due_at:
          checkForm.value.result === 'return' && checkForm.value.revisionDue
            ? fromBeijingInput(checkForm.value.revisionDue)
            : null,
      })
    } else {
      data = await getFinal(props.paperId, props.conferenceId)
    }

    apply(data)
    if (action !== 'read') {
      notice.value = action === 'submit' ? '定稿已正式提交，等待检查。' : '检查结果已保存。'
    }
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '请求失败，请刷新核对结果后再操作。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 手动刷新前提醒未提交内容将被覆盖
async function reload() {
  if (await confirmAction('刷新会重新读取已提交内容，未提交的输入将被覆盖。是否继续？')) {
    run()
  }
}

// 同步文件上传忙碌状态给父组件
function setUploading(value) {
  uploading.value = value
  emit('busy', value)
}

// 拼接指定作者的署名单位说明
function units(author) {
  return state.value.affiliations
    .filter(unit => author.affiliation_ids.includes(unit.id))
    .map(unit => `${unit.institution} ${unit.department}（邮编：${unit.postal_code}）`)
    .join('；')
}

// 等待父组件就绪后加载定稿数据
watch(
  () => props.disabled,
  disabled => {
    if (!disabled && !started) {
      started = true
      run()
    }
  },
  { immediate: true },
)
</script>

<template>
  <section class="final-panel" aria-label="定稿提交与检查">
    <!-- 顶部标题与刷新操作 -->
    <div class="refresh-heading">
      <h4>定稿提交与检查</h4>
      <RefreshButton label="刷新定稿" :busy="busy" :disabled="blocked" @click="reload" />
    </div>

    <!-- 错误与操作提示 -->
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <template v-if="state">
      <!-- 定稿状态摘要与只读署名信息 -->
      <p>
        <strong>{{ labels[state.status] }}</strong>
        <span v-if="state.content_version"> · 第 {{ state.content_version }} 次提交</span>
      </p>
      <p>提交期限：{{ new Date(state.due_at).toLocaleString() }}</p>
      <p v-if="state.lock_reason">{{ state.lock_reason }}</p>

      <details>
        <summary>署名作者与单位（只读）</summary>
        <ol>
          <li v-for="author in state.authors" :key="author.id">
            {{ author.name }} / {{ author.pinyin }} · {{ author.email }}
            <span v-if="author.is_co_first"> · 共同第一作者</span>
            <span v-if="author.corresponding_order"> · 第 {{ author.corresponding_order }} 通讯作者</span>
            <p>{{ units(author) }}</p>
          </li>
        </ol>
      </details>

      <!-- 定稿内容与文件表单 -->
      <form @submit.prevent="run('submit')">
        <fieldset :disabled="blocked || !!conferenceId || !state.can_submit">
          <legend>定稿内容</legend>
          <label v-for="[field, label, limit] in textFields" :key="field">
            {{ label }}
            <textarea
              v-model="form[field]"
              :rows="field.startsWith('title') ? 2 : 5"
              required
              :maxlength="limit"
            />
          </label>
        </fieldset>

        <!-- 作者可提交时显示上传控件，否则展示只读文件链接 -->
        <PaperFiles
          v-if="!conferenceId && state.can_submit"
          conference-id=""
          :paper-id="paperId"
          final-mode
          v-model:body="body"
          v-model:attachments="attachments"
          :disabled="blocked"
          @busy="setUploading"
          @session-expired="emit('session-expired')"
        />
        <template v-else>
          <p v-if="body">
            <a :href="`/api/files/${body.id}/content`" target="_blank" rel="noopener" :title="body.original_name">预览定稿 PDF</a>
            ·
            <a :href="`/api/files/${body.id}/content?disposition=attachment`" target="_blank" rel="noopener">下载正文</a>
          </p>
          <ul>
            <li v-for="file in attachments" :key="file.id">
              <a :href="`/api/files/${file.id}/content?disposition=attachment`" target="_blank" rel="noopener">下载 {{ file.original_name }}</a>
            </li>
          </ul>
        </template>

        <template v-if="!conferenceId && state.can_submit">
          <p>请检查最终内容和署名，正式提交后等待管理员检查。</p>
          <button :disabled="blocked || !body">
            {{ state.status === 'returned' ? '重新提交定稿' : '正式提交定稿' }}
          </button>
        </template>
      </form>

      <!-- 管理员定稿检查表单 -->
      <form v-if="conferenceId && state.can_check" @submit.prevent="run('check')">
        <fieldset :disabled="blocked">
          <legend>检查当前定稿</legend>
          <p>请打开PDF，核对文件可读性、署名和材料完整性。</p>
          <label>
            检查结果
            <select v-model="checkForm.result">
              <option value="pass">通过</option>
              <option value="return">退回修改</option>
            </select>
          </label>
          <label>
            检查说明
            <textarea
              v-model="checkForm.comment"
              :required="checkForm.result === 'return'"
              maxlength="10000"
              rows="3"
            />
          </label>
          <label v-if="checkForm.result === 'return'">
            修改期限（北京时间，截止后退回必填）
            <input v-model="checkForm.revisionDue" type="datetime-local" />
          </label>
          <button>保存检查结果</button>
        </fieldset>
      </form>

      <!-- 历史检查记录 -->
      <details v-if="state.checks.length" open>
        <summary>检查记录</summary>
        <ul>
          <li v-for="check in state.checks" :key="check.id">
            第 {{ check.checked_version }} 次提交 · {{ check.result === 'pass' ? '通过' : '退回修改' }} · {{ new Date(check.checked_at).toLocaleString() }}
            <p class="check-comment">{{ check.comment || '无补充说明' }}</p>
          </li>
        </ul>
      </details>
    </template>
  </section>
</template>

<style scoped>
.final-panel { border-top: 1px solid #e3e3e3; margin-top: 20px; padding-top: 16px; }
fieldset { min-width: 0; border: 1px solid #e3e3e3; margin: 16px 0; padding: 12px; }
label { display: block; margin: 12px 0; }
textarea,select,input { display: block; width: 100%; padding: 8px; box-sizing: border-box; font: inherit; }
.check-comment { white-space: pre-wrap; overflow-wrap: anywhere; }
li { overflow-wrap: anywhere; margin: 8px 0; }
a { color: #476f80; }
</style>
