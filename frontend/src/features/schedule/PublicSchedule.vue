<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { getSchedule } from '../../api/schedule.js'
import { toBeijingInput } from '../conferences/timeline.js'

// 组件属性与状态
const props = defineProps({ conferenceId: { type: String, required: true } })

const items = ref([])
const error = ref('')
const busy = ref(false)

let alive = true // 组件卸载后忽略延迟返回的响应

// 按北京时间日期（YYYY-MM-DD）分组日程活动
const days = computed(() => {
  const groups = {}
  for (const item of items.value) {
    const day = toBeijingInput(item.starts_at).slice(0, 10)
    ;(groups[day] ||= []).push(item)
  }
  return groups
})

// 加载公开会议日程
async function load() {
  busy.value = true
  error.value = ''
  items.value = []
  try {
    const data = await getSchedule(props.conferenceId)
    if (alive) items.value = data
  } catch (failure) {
    if (alive) error.value = failure.message || '日程暂时无法读取。'
  } finally {
    if (alive) busy.value = false
  }
}

onMounted(load)
onUnmounted(() => {
  alive = false
})
</script>

<template>
  <section aria-label="公开会议日程">
    <!-- 顶部标题与刷新 -->
    <div class="refresh-heading">
      <h4>会议日程（北京时间）</h4>
      <RefreshButton label="刷新日程" :busy="busy" :disabled="busy" @click="load" />
    </div>

    <!-- 错误与空状态 -->
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="!busy && !error && !items.length">日程待公布。</p>

    <!-- 按日期分组的日程列表 -->
    <section v-for="(events, day) in days" :key="day">
      <h5>{{ day }}</h5>
      <ul>
        <li v-for="event in events" :key="event.id">
          <strong>{{ event.title }}</strong> · {{ event.location }}<span v-if="event.speaker_name"> · {{ event.speaker_name }}</span>
          <p>{{ toBeijingInput(event.starts_at).replace('T', ' ') }} — {{ toBeijingInput(event.ends_at).replace('T', ' ') }}</p>
        </li>
      </ul>
    </section>
  </section>
</template>
