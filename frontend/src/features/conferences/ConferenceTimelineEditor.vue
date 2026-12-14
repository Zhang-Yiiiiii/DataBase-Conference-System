<script setup>
import { onMounted, ref } from 'vue'
import { getConferenceTimeline, updateConferenceTimeline } from '../../api/conferences'
import { timelineGroups } from './timeline.js'
import { toBeijingInput, fromBeijingInput } from '../../utils/datetime.js'

// 组件属性与事件
const props = defineProps({ conferenceId: { type: String, required: true } })
const emit = defineEmits(['close', 'session-expired', 'busy'])

// 扁平化的时间线字段键列表
const keys = timelineGroups.flatMap(group => group.fields.map(([key]) => key))

// 表单数据与服务端原始状态
const form = ref({})
const original = ref({}) // 保留服务端原始时间，便于未修改字段精准回传
const name = ref('')
const etag = ref('') // 乐观锁版本标记

// 权限与交互提示状态
const busy = ref(false)
const readOnly = ref(false) // 评审分配发布后时间线只读
const published = ref(false) // 会议发布后仅允许延长摘要和正文截止时间
const conflict = ref(false)
const error = ref('')
const notice = ref('')

/**
 * reload为true时加载服务器时间，否则提交完整表单。
 * 冲突时保留用户输入，重新加载后才替换表单。请求期间通知父组件禁用切换。
 */
async function submit(reload = false) {
  if (busy.value || (!reload && (readOnly.value || !etag.value || conflict.value))) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''

  try {
    const data = Object.fromEntries(keys.map(key => [key, fromBeijingInput(form.value[key], original.value[key])]))
    const result = reload
      ? await getConferenceTimeline(props.conferenceId)
      : await updateConferenceTimeline(props.conferenceId, data, etag.value)
    if (!result.etag) throw new Error('读取版本失败，请重新加载时间线。')

    // 统一按北京时间显示，与浏览器所在时区无关
    form.value = Object.fromEntries(keys.map(key => [key, toBeijingInput(result.data[key])]))
    original.value = result.data
    name.value = result.data.name
    published.value = result.data.is_published || result.data.published_at !== null
    readOnly.value = result.data.assignment_published
    etag.value = result.etag
    conflict.value = false
    notice.value = reload ? '已加载最新时间配置。' : '时间配置已保存。'
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    if (failure.code === 'ASSIGNMENT_ALREADY_PUBLISHED') readOnly.value = true
    conflict.value = failure.code === 'CONFERENCE_CONFLICT'
    error.value = conflict.value
      ? '会议资料已被修改，本次输入尚未保存。加载最新时间线会替换当前输入，请先保留需要的内容。'
      : failure.message || '操作失败，请稍后重试。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

onMounted(() => submit(true))
</script>

<template>
  <form class="timeline-editor" aria-label="会议时间线配置" :aria-busy="busy" @submit.prevent="submit()">
    <!-- 标题与编辑限制提示 -->
    <h3>时间线配置<span v-if="name"> · {{ name }}</span></h3>
    <p class="form-hint">按北京时间（UTC+8）填写。会议发布前须补齐全部时间。</p>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>
    <p v-if="readOnly" class="form-hint">评审分配已发布，时间配置只读。</p>
    <p v-else-if="published" class="form-hint">已发布会议仅可延长摘要和正文截止时间。</p>

    <!-- 分组时间配置输入区 -->
    <template v-if="etag">
      <fieldset
        class="timeline-group"
        v-for="group in timelineGroups"
        :key="group.title"
        :disabled="busy || readOnly"
      >
        <legend>{{ group.title }}</legend>
        <div v-for="[key, label] in group.fields" :key="key">
          <label :for="`timeline-${key}`">{{ label }}</label>
          <input
            :id="`timeline-${key}`"
            v-model="form[key]"
            type="datetime-local"
            step="1"
            :disabled="published && !['abstract_due_at', 'paper_due_at'].includes(key)"
            :required="published && ['abstract_due_at', 'paper_due_at'].includes(key)"
          />
        </div>
      </fieldset>

      <details class="inline-help">
        <summary>时间设置规则</summary>
        <p>摘要截止控制作者信息编辑期，正文截止控制论文内容修改期。初审截止可与 rebuttal 开始相同，复评截止可与结果发布时间相同；其余相邻评审阶段按顺序递增。报名和会议结束时间须晚于各自开始时间。</p>
      </details>
    </template>

    <!-- 底部操作按钮 -->
    <div class="actions form-actions">
      <button v-if="etag && !readOnly" :disabled="busy || conflict">保存时间配置</button>
      <button v-if="conflict || !etag" type="button" class="secondary" :disabled="busy" @click="submit(true)">
        加载最新时间线
      </button>
      <button type="button" class="secondary" :disabled="busy" @click="emit('close')">关闭配置</button>
    </div>
  </form>
</template>

<style scoped>
.timeline-editor { margin-top: 24px; padding-top: 16px; border-top: 1px solid #e3e3e3; }
h3 { font-size: 17px; overflow-wrap: anywhere; }
fieldset { margin: 20px 0; padding: 0 16px 16px; border: 1px solid #e3e3e3; border-radius: 3px; min-width: 0; }
legend { padding: 0 6px; font-size: 15px; font-weight: 600; }
input { min-width: 0; }
</style>
