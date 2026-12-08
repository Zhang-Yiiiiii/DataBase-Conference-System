<script setup>
import { onMounted, ref } from 'vue'
import { getConferenceDetails, updateConferenceDetails } from '../../api/conferences'

// 组件属性与事件
const props = defineProps({ conferenceId: { type: String, required: true } })
const emit = defineEmits(['close', 'updated', 'session-expired', 'busy'])

// 基本资料字段定义：[字段名, 显示标签]
const fields = [
  ['name', '会议名称'],
  ['introduction', '会议介绍'],
  ['call_for_papers', '征文说明'],
  ['writing_requirements', '论文写作要求'],
  ['venue', '会议地点'],
  ['accommodation_info', '住宿说明'],
  ['transport_info', '交通说明'],
]

// 表单与请求状态
const form = ref({})
const etag = ref('') // 乐观锁版本标记
const busy = ref(false)
const error = ref('')
const notice = ref('')
const conflict = ref(false) // 并发冲突标记

/**
 * reload为true时加载资料，false时保存表单。
 * 版本冲突保留输入，用户点击重新加载后才用服务器资料替换。
 * 请求期间通知父组件禁用切换和退出操作。
 */
async function submit(reload = false) {
  if (busy.value) return
  error.value = ''
  notice.value = ''

  if (!reload && !form.value.name?.trim()) {
    error.value = '请填写会议名称。'
    return
  }
  if (!reload && !etag.value) {
    error.value = '请先加载会议资料。'
    return
  }

  busy.value = true
  emit('busy', true)
  try {
    const data = Object.fromEntries(fields.map(([key]) => [key, form.value[key]?.trim() || null]))
    const result = reload
      ? await getConferenceDetails(props.conferenceId)
      : await updateConferenceDetails(props.conferenceId, data, etag.value)
    if (!result.etag) throw new Error('读取版本失败，请重新加载资料。')

    etag.value = result.etag
    form.value = Object.fromEntries(fields.map(([key]) => [key, result.data[key] || '']))
    conflict.value = false
    notice.value = reload ? '已加载最新资料。' : '会议资料已保存。'
    emit('updated', result.data)
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    conflict.value = failure.code === 'CONFERENCE_CONFLICT'
    error.value = conflict.value
      ? '其他管理员已修改资料，本次输入尚未保存。重新加载会替换当前输入，请先保留需要的内容。'
      : failure.message || '操作失败，请稍后重试。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

onMounted(() => submit(true))
</script>

<template>
  <form class="conference-editor" aria-label="编辑会议基本资料" :aria-busy="busy" @submit.prevent="submit()">
    <!-- 标题与反馈提示 -->
    <h3>编辑会议基本资料</h3>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <!-- 分组基本资料表单 -->
    <template v-if="etag">
      <fieldset
        v-for="group in [
          { title: '会议与征文', keys: ['name', 'introduction', 'call_for_papers', 'writing_requirements'] },
          { title: '参会指引', keys: ['venue', 'accommodation_info', 'transport_info'] }
        ]"
        :key="group.title"
        class="form-section"
      >
        <legend>{{ group.title }}</legend>
        <template v-for="[key, label] in fields.filter(([key]) => group.keys.includes(key))" :key="key">
          <label :for="`conference-edit-${key}`">
            {{ label }}{{ ['name','introduction','call_for_papers','writing_requirements','venue'].includes(key) ? '（发布必填）' : '（选填）' }}
          </label>
          <input
            v-if="key === 'name' || key === 'venue'"
            :id="`conference-edit-${key}`"
            v-model="form[key]"
            :required="key === 'name'"
            :disabled="busy"
          />
          <textarea
            v-else
            :id="`conference-edit-${key}`"
            v-model="form[key]"
            :disabled="busy"
            rows="4"
          ></textarea>
        </template>
      </fieldset>
    </template>

    <!-- 底部操作按钮 -->
    <div class="actions form-actions">
      <button v-if="etag" :disabled="busy || conflict">保存资料</button>
      <button v-if="conflict || !etag" type="button" class="secondary" :disabled="busy" @click="submit(true)">
        加载最新资料
      </button>
      <button type="button" class="secondary" :disabled="busy" @click="emit('close')">关闭编辑</button>
    </div>
  </form>
</template>

<style scoped>
.conference-editor { margin-top: 24px; padding-top: 16px; border-top: 1px solid #e3e3e3; }
h3 { font-size: 17px; }
</style>
