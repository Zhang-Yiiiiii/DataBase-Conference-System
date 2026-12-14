<script setup>
import { formatDateTime } from '../../utils/datetime.js'
import { computed, onMounted, ref } from 'vue'
import { request } from '../../api/client.js'

// 组件属性：section 决定展示紧急通知、全部公告、下载资料或委员会成员
const props = defineProps({
  section: { type: String, required: true },
  conferenceId: { type: String, required: true },
})

// 数据与请求状态
const announcements = ref([])
const resources = ref([])
const members = ref([])
const scope = ref('current') // current | history
const error = ref('')
const busy = ref(false)

// 紧急通知模式仅保留标记为紧急的公告
const visibleAnnouncements = computed(() =>
  props.section === 'urgent'
    ? announcements.value.filter(item => item.is_urgent)
    : announcements.value,
)

// 按当前栏目加载对应公开内容
async function load() {
  busy.value = true
  error.value = ''
  try {
    const base = `/conferences/${props.conferenceId}`
    if (props.section === 'resources') {
      resources.value = await request(`${base}/resources`)
    } else if (props.section === 'members') {
      members.value = await request(`${base}/members`)
    } else {
      announcements.value = await request(`${base}/announcements?scope=${scope.value}`)
    }
  } catch (failure) {
    error.value = failure.message
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <section>
    <!-- 错误提示与重试 -->
    <p v-if="error" role="alert" class="form-error">
      {{ error }} <button @click="load">重试</button>
    </p>

    <!-- 会议通知 / 紧急通知 -->
    <template v-if="section === 'announcements' || (section === 'urgent' && visibleAnnouncements.length)">
      <h4>{{ section === 'urgent' ? '紧急通知' : '会议通知' }}</h4>
      <select
        v-if="section === 'announcements'"
        v-model="scope"
        :disabled="busy"
        aria-label="公告范围"
        @change="load"
      >
        <option value="current">当前通知</option>
        <option value="history">历史通知</option>
      </select>
      <article v-for="item in visibleAnnouncements" :key="item.id">
        <h5>{{ item.is_urgent ? '【紧急】' : '' }}{{ item.title }}</h5>
        <p class="content">{{ item.content }}</p>
        <small>
          {{ item.publisher_name }} · 有效至 {{ formatDateTime(item.valid_until) }}（北京时间）
        </small>
        <p v-if="item.pdf_file_id">
          <a :href="`/api/files/${item.pdf_file_id}/content`" target="_blank" rel="noopener noreferrer">
            查看公告PDF
          </a>
        </p>
      </article>
      <p v-if="!busy && !announcements.length">
        暂无{{ scope === 'current' ? '当前' : '历史' }}通知。
      </p>
    </template>

    <!-- 会议资料下载 -->
    <template v-if="section === 'resources'">
      <h4>会议资料下载</h4>
      <article v-for="item in resources" :key="item.id">
        <a :href="`/api/files/${item.file_id}/content?disposition=attachment`">{{ item.title }}</a>
        <p class="content">{{ item.description }}</p>
      </article>
      <p v-if="!busy && !resources.length">暂无公开资料。</p>
    </template>

    <!-- 主席与委员会成员 -->
    <template v-if="section === 'members'">
      <h2>主席与委员会</h2>
      <article v-for="item in members" :key="item.id">
        <strong>{{ item.name }}</strong> · {{ item.positions.join('、') }}
        <p class="content">{{ item.biography }}</p>
        <a v-if="item.homepage_url" :href="item.homepage_url" target="_blank" rel="noopener noreferrer">
          个人主页
        </a>
      </article>
      <p v-if="!busy && !members.length">成员资料尚未公布。</p>
    </template>
  </section>
</template>

<style scoped>
article { padding:14px 0; border-bottom:1px solid #e3e3e3; overflow-wrap:anywhere; } .content { white-space:pre-wrap; } h5 { font-size:16px; margin:8px 0; }
</style>
