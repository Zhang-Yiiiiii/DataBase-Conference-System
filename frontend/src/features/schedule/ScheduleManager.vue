<script setup>
import { confirmAction } from '../../components/confirmation.js'
import RefreshButton from '../../components/RefreshButton.vue'
import { ref, onMounted } from 'vue'
import { getSchedule, saveEvent, deleteEvent } from '../../api/schedule.js'
import { toBeijingInput, fromBeijingInput } from '../conferences/timeline.js'

// 组件属性与事件
const props = defineProps({ conferenceId: { type: String, required: true } })
const emit = defineEmits(['busy', 'close', 'session-expired'])

// 日程列表、可选报告及表单状态
const state = ref({ items: [], talks: [] })
const form = ref(null)
const original = ref(null) // 当前编辑的原始日程，新增时为 null
const busy = ref(false)
const error = ref('')
const notice = ref('')

// 打开新增或编辑表单，切换前确认是否丢弃未保存输入
async function edit(event = null) {
  if (form.value && !await confirmAction('切换活动会丢弃未保存输入，是否继续？')) return
  original.value = event
  form.value = event
    ? {
        event_type: event.event_type,
        name: event.name || '',
        talk_id: event.talk_id || '',
        starts_at: toBeijingInput(event.starts_at),
        ends_at: toBeijingInput(event.ends_at),
        location: event.location,
        is_published: event.is_published,
      }
    : {
        event_type: 'activity',
        name: '',
        talk_id: '',
        starts_at: toBeijingInput(state.value.conference_starts_at),
        ends_at: '',
        location: '',
        is_published: false,
      }
  error.value = ''
  notice.value = ''
}

/** action决定刷新、保存或删除；保存失败保留输入，时间转换保留未修改值的精度。 */
async function run(action = 'load', event = null) {
  if (busy.value) return
  if (action === 'load' && form.value && !await confirmAction('重新加载会丢弃未保存输入，是否继续？')) return
  if (action === 'delete' && !await confirmAction(`删除“${event.title}”的日程安排？`)) return

  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''
  try {
    if (action === 'save') {
      const data = {
        ...form.value,
        name: form.value.event_type === 'activity' ? form.value.name : null,
        talk_id: form.value.event_type === 'talk' ? form.value.talk_id : null,
        starts_at: fromBeijingInput(form.value.starts_at, original.value?.starts_at),
        ends_at: fromBeijingInput(form.value.ends_at, original.value?.ends_at),
      }
      await saveEvent(props.conferenceId, data, original.value?.id, original.value?.etag)
      form.value = null
      original.value = null
      notice.value = '日程已保存。'
    } else if (action === 'delete') {
      await deleteEvent(props.conferenceId, event.id, event.etag)
      if (original.value?.id === event.id) {
        form.value = null
        original.value = null
      }
      notice.value = '日程已删除。'
    } else {
      form.value = null
      original.value = null
    }

    state.value = await getSchedule(props.conferenceId, true)
    if (action !== 'load') {
      window.dispatchEvent(new Event('conference-publication-changed'))
    }
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '请求失败，请刷新核对当前安排。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 关闭管理面板前确认未保存修改
async function close() {
  if (!form.value || await confirmAction('关闭日程管理？未保存输入将被丢弃。')) {
    emit('close')
  }
}

onMounted(() => run())
</script>

<template>
  <section class="schedule-manager" aria-label="日程管理">
    <!-- 顶部标题与刷新 -->
    <div class="refresh-heading">
      <h3>日程安排</h3>
      <RefreshButton label="重新加载" :busy="busy" :disabled="busy" @click="run()" />
    </div>

    <!-- 填写说明、状态提示与操作入口 -->
    <p>按北京时间填写。地点名称请保持一致，同一地点或嘉宾的时段不能重叠。</p>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>
    <button :disabled="busy" @click="edit()">新增活动</button>
    <button class="secondary" :disabled="busy" @click="close">关闭</button>
    <p>
      会议范围：{{ toBeijingInput(state.conference_starts_at).replace('T', ' ') }} 至 {{ toBeijingInput(state.conference_ends_at).replace('T', ' ') }}
    </p>

    <!-- 新增 / 编辑日程表单 -->
    <form v-if="form" @submit.prevent="run('save')">
      <fieldset :disabled="busy">
        <legend>{{ original ? '编辑日程' : '新增日程' }}</legend>
        <label>
          活动类型
          <select v-model="form.event_type">
            <option value="activity">普通活动（开幕式、茶歇等）</option>
            <option value="talk">主题报告</option>
          </select>
        </label>
        <label v-if="form.event_type === 'activity'">
          活动名称
          <input v-model="form.name" required maxlength="200" />
        </label>
        <label v-else>
          选择本会议报告
          <select v-model="form.talk_id" required>
            <option value="" disabled>请选择报告</option>
            <option v-for="talk in state.talks" :key="talk.id" :value="talk.id">
              {{ talk.title }} · {{ talk.speaker_name }} · {{ talk.topic_name }}{{ talk.can_publish ? '' : '（尚未公开）' }}
            </option>
          </select>
        </label>
        <p v-if="form.event_type === 'talk' && !state.talks.length">
          请先在“专题与报告”中添加主题报告。
        </p>
        <label>
          开始时间
          <input v-model="form.starts_at" type="datetime-local" step="1" required />
        </label>
        <label>
          结束时间
          <input v-model="form.ends_at" type="datetime-local" step="1" required />
        </label>
        <label>
          地点
          <input v-model="form.location" list="schedule-locations" required maxlength="200" />
        </label>
        <datalist id="schedule-locations">
          <option
            v-for="location in [...new Set(state.items.map(item => item.location))]"
            :key="location"
            :value="location"
          />
        </datalist>
        <label class="check">
          <input v-model="form.is_published" type="checkbox" />公开此日程
        </label>
        <button>保存日程</button>
      </fieldset>
    </form>

    <!-- 已安排日程列表 -->
    <ul>
      <li v-for="item in state.items" :key="item.id">
        <strong>{{ item.title }}</strong> · {{ item.location }}<span v-if="item.speaker_name"> · {{ item.speaker_name }}</span>
        <p>{{ toBeijingInput(item.starts_at).replace('T', ' ') }} — {{ toBeijingInput(item.ends_at).replace('T', ' ') }}</p>
        <p>{{ item.publicly_visible ? '公开可见' : item.is_published ? '已设置公开，所属会议、专题或报告尚未公开' : '未公开' }}</p>
        <button class="secondary" :disabled="busy" @click="edit(item)">编辑</button>
        <button class="secondary" :disabled="busy" @click="run('delete', item)">删除</button>
      </li>
    </ul>
    <p v-if="!state.items.length">尚未安排日程。</p>
  </section>
</template>

<style scoped>
.schedule-manager { margin-top: 20px; padding: 16px; border: 1px solid #e3e3e3; border-radius: 3px; }button { margin: 6px; }label { display: block; margin: 12px 0; }input,select { display: block; width: 100%; box-sizing: border-box; padding: 8px; font: inherit; }fieldset { min-width: 0; border: 1px solid #e3e3e3; margin: 16px 0; }li { padding: 12px 0; overflow-wrap: anywhere; }.check { display: flex; align-items: center; gap: 8px; }.check input { width: auto; }
</style>
