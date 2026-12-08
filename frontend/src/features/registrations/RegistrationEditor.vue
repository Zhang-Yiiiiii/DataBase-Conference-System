<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { ref, onMounted } from 'vue'
import { confirmAction } from '../../components/confirmation.js'
import { getRegistration, saveRegistration, cancelRegistration } from '../../api/registrations.js'

// 组件属性与事件
const props = defineProps({
  conferenceId: { type: String, required: true },
  userId: { type: String, default: '' }, // 有值时表示管理员代改指定用户
  profile: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['busy', 'close', 'updated', 'session-expired'])

// 报名详情、版本标识与表单状态
const state = ref(null)
const etag = ref('')
const form = ref({})
const status = ref('active')
const busy = ref(false)
const error = ref('')
const notice = ref('')

// 基础参会信息字段定义：[字段名, 显示标签, 最大长度]
const fields = [
  ['name', '姓名', 100],
  ['email', '联系邮箱', 254],
  ['phone', '电话', 32],
  ['institution', '单位', 200],
  ['department', '二级单位', 200],
]

// 将后端返回的报名记录同步到表单，缺省值回退到个人资料或会议日期
function apply(result) {
  state.value = result.data
  etag.value = result.etag
  const saved = result.data.record
  form.value = Object.fromEntries(fields.map(([key]) => [key, saved?.[key] || props.profile[key] || '']))
  form.value.attendance_start_date = saved?.attendance_start_date || result.data.conference_start_date || ''
  form.value.attendance_end_date = saved?.attendance_end_date || result.data.conference_end_date || ''
  form.value.remarks = saved?.remarks || ''
  status.value = saved?.status || 'active'
}

/** action表示读取、保存或取消；管理员编辑使用userId，本人编号由后端会话确定。 */
async function run(action = 'read') {
  if (busy.value) return
  if (action === 'cancel' && !await confirmAction('确认取消本次参会报名？')) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''
  try {
    if (action === 'cancel') await cancelRegistration(props.conferenceId, etag.value)
    const payload = {
      ...form.value,
      remarks: form.value.remarks?.trim() || null,
      ...(props.userId ? { status: status.value } : {}),
    }
    const result = action === 'save'
      ? await saveRegistration(props.conferenceId, payload, etag.value, props.userId)
      : await getRegistration(props.conferenceId, props.userId)
    apply(result)
    if (action !== 'read') {
      notice.value = '报名资料已更新。'
      emit('updated')
    }
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '请求失败，请刷新核对结果。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 重新加载前二次确认，防止覆盖未保存的输入
async function reload() {
  if (await confirmAction('重新加载会覆盖未保存内容，是否继续？')) await run()
}

// 关闭报名表前二次确认
async function close() {
  if (await confirmAction('关闭报名表？请确认需要的内容已经保存。')) emit('close')
}

// 组件挂载后拉取最新报名信息
onMounted(() => run())
</script>

<template>
  <section class="registration-editor" aria-label="参会报名表">
    <!-- 标题、刷新与状态提示 -->
    <div class="refresh-heading">
      <h3>{{ state?.conference_name || '参会报名' }}</h3>
      <RefreshButton label="重新加载" :busy="busy" :disabled="busy" @click="reload" />
    </div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>
    <div class="actions">
      <button class="secondary" :disabled="busy" @click="close">关闭</button>
    </div>

    <!-- 报名概况与参会资料表单 -->
    <template v-if="state">
      <p>状态：{{ { not_registered: '尚未报名', active: '报名有效', cancelled: '已取消' }[state.state] }}</p>
      <p>会议日期：{{ state.conference_start_date }} 至 {{ state.conference_end_date }}</p>
      <p v-if="state.lock_reason">{{ state.lock_reason }}<span v-if="userId">；当前为管理员代改入口。</span></p>

      <form @submit.prevent="run('save')">
        <fieldset :disabled="busy || (!userId && !state.can_edit)">
          <legend>参会资料</legend>
          <div class="field-grid">
            <label v-for="[key, label, limit] in fields" :key="key">
              {{ label }}
              <input v-model="form[key]" :type="key === 'email' ? 'email' : 'text'" required :maxlength="limit" />
            </label>
            <label>
              参会开始日期
              <input
                v-model="form.attendance_start_date"
                type="date"
                required
                :min="state.conference_start_date"
                :max="state.conference_end_date"
              />
            </label>
            <label>
              参会结束日期
              <input
                v-model="form.attendance_end_date"
                type="date"
                required
                :min="form.attendance_start_date || state.conference_start_date"
                :max="state.conference_end_date"
              />
            </label>
          </div>

          <label>
            备注
            <textarea v-model="form.remarks" maxlength="2000" rows="3" />
          </label>
          <label v-if="userId">
            报名状态
            <select v-model="status">
              <option value="active">有效</option>
              <option value="cancelled">已取消</option>
            </select>
          </label>

          <button>{{ userId ? '保存代改资料' : state.state === 'cancelled' ? '恢复报名' : state.state === 'active' ? '保存修改' : '确认报名' }}</button>
          <button v-if="!userId && state.state === 'active'" type="button" class="secondary" @click="run('cancel')">取消报名</button>
        </fieldset>
      </form>
    </template>
  </section>
</template>

<style scoped>
.registration-editor { border: 1px solid #e3e3e3; padding: 16px; margin: 16px 0; border-radius: 3px; }
fieldset { min-width: 0; border: 0; padding: 0; }label { display: block; margin: 12px 0; }
input,textarea,select { display: block; box-sizing: border-box; width: 100%; padding: 8px; font: inherit; }
button { margin-right: 8px; }
</style>
