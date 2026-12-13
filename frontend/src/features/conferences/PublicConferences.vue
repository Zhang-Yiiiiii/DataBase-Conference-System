<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { getPublicConference, listPublicConferences } from '../../api/portal'
import { timelineGroups } from './timeline.js'
import PublicContent from '../portal/PublicContent.vue'
import PublicProgram from '../program/PublicProgram.vue'
import PublicSchedule from '../schedule/PublicSchedule.vue'

// 门户栏目配置与基础状态
const tab = ref('about')
const tabs = [
  ['about', '会议介绍'],
  ['call', '会议征文'],
  ['program', '专家与报告'],
  ['schedule', '会议日程'],
  ['content', '重要通知'],
]

const items = ref([])
const page = ref(1)
const total = ref(0)
const detail = ref(null)
const selectedId = ref('') // 地址栏 #conference/<id> 解析出的当前会议 ID
const busy = ref(false)
const error = ref('')

const pages = computed(() => Math.max(1, Math.ceil(total.value / 10)))

// 会议详情文本区块映射（按当前栏目筛选展示）
const textFields = [
  ['introduction', '会议介绍'],
  ['call_for_papers', '征文说明'],
  ['writing_requirements', '论文写作要求'],
  ['venue', '会议地点'],
  ['accommodation_info', '住宿说明'],
  ['transport_info', '交通说明'],
]

let requestId = 0 // 防止并发或过期的异步响应覆盖当前视图

// 将日期按北京时间展示，供公开会议列表和详情共用
function formatDate(value) {
  if (!value) return '待公布'
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(value))
}

/**
 * targetPage是列表页码，地址中的conference编号决定是否打开详情。
 * 重新请求前清空旧详情，防止下架后继续显示上一次读取的内容。
 */
async function load(targetPage = page.value) {
  const currentId = ++requestId
  busy.value = true
  error.value = ''
  detail.value = null
  selectedId.value = /^#conference\/(\d+)$/.exec(window.location.hash)?.[1] || ''
  const conferenceId = selectedId.value

  try {
    const result = await listPublicConferences(targetPage)
    if (currentId !== requestId) return
    items.value = result.items
    total.value = result.total
    page.value = result.page

    if (conferenceId) {
      const loaded = await getPublicConference(conferenceId)
      if (currentId === requestId) detail.value = loaded
    }
  } catch (failure) {
    if (currentId === requestId) error.value = failure.message || '读取会议失败，请稍后重试。'
  } finally {
    if (currentId === requestId) busy.value = false
  }
}

// 显式回调避免把浏览器事件误当作页码传入load
function refresh() {
  load(1)
}

// 监听路由变化与管理端发布状态变更事件
onMounted(() => {
  refresh()
  window.addEventListener('hashchange', refresh)
  window.addEventListener('conference-publication-changed', refresh)
})

onUnmounted(() => {
  requestId++
  window.removeEventListener('hashchange', refresh)
  window.removeEventListener('conference-publication-changed', refresh)
})
</script>

<template>
  <section class="public-conferences" aria-label="公开会议" :aria-busy="busy">
    <!-- 加载与错误状态 -->
    <p v-if="busy" class="form-hint" role="status">正在加载会议…</p>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>

    <!-- 单场会议门户详情视图 -->
    <template v-if="selectedId">
      <p><a href="#conferences">返回会议列表</a></p>
      <article v-if="detail">
        <h1>{{ detail.name }}</h1>
        <p class="form-hint">
          {{ formatDate(detail.starts_at) }} 至 {{ formatDate(detail.ends_at) }} · {{ detail.venue }}
        </p>

        <!-- 投稿与报名快捷入口 -->
        <div class="portal-actions">
          <a class="button-link" :href="`#papers/${detail.id}`">进入投稿系统</a>
          <a :href="`#registrations/${detail.id}`">参会报名</a>
        </div>

        <!-- 会议门户栏目导航 -->
        <nav class="module-tabs" aria-label="会议门户栏目">
          <button
            v-for="[value, label] in tabs"
            :key="value"
            :class="{ active: tab === value }"
            @click="tab = value"
          >
            {{ label }}
          </button>
        </nav>

        <!-- 各栏目对应的子组件内容 -->
        <PublicContent v-if="tab === 'content'" :key="detail.id" :conference-id="detail.id" section="announcements" />
        <PublicContent v-if="tab === 'about'" :key="`urgent-${detail.id}`" :conference-id="detail.id" section="urgent" />
        <PublicContent v-if="tab === 'program'" :key="`members-${detail.id}`" :conference-id="detail.id" section="members" />
        <PublicContent v-if="tab === 'call'" :key="`resources-${detail.id}`" :conference-id="detail.id" section="resources" />
        <PublicProgram v-if="tab === 'program'" :key="detail.id" :conference-id="detail.id" />
        <PublicSchedule v-if="tab === 'schedule'" :key="detail.id" :conference-id="detail.id" />

        <!-- 会议介绍与征文类文本段落 -->
        <section v-for="[key, label] in textFields" :key="key">
          <template
            v-if="detail[key] && (tab === 'about'
              ? ['introduction', 'venue', 'accommodation_info', 'transport_info'].includes(key)
              : tab === 'call' && ['call_for_papers', 'writing_requirements'].includes(key))"
          >
            <h4>{{ label }}</h4>
            <p class="content">{{ detail[key] }}</p>
          </template>
        </section>

        <!-- 征文重要日期 -->
        <template v-if="tab === 'call'">
          <h4>重要日期</h4>
          <p class="form-hint">以下时间均为北京时间（UTC+8）。</p>
          <dl v-for="group in timelineGroups" :key="group.title" class="dates">
            <div v-for="[key, label] in group.fields" :key="key">
              <dt>{{ label }}</dt>
              <dd>{{ formatDate(detail[key]) }}</dd>
            </div>
          </dl>
        </template>

        <!-- 主办与协办单位 -->
        <template v-if="tab === 'about'">
          <h4>组织单位</h4>
          <ul class="organizations">
            <li v-for="unit in detail.organizations" :key="unit.id">
              <span class="form-hint">{{ unit.organization_type === 'host' ? '主办单位' : '协办单位' }}</span>
              <component
                :is="unit.website_url ? 'a' : 'span'"
                :href="unit.website_url || undefined"
                :target="unit.website_url ? '_blank' : undefined"
                :rel="unit.website_url ? 'noopener noreferrer' : undefined"
              >
                <img v-if="unit.logo_file_id" class="unit-logo" :src="`/api/files/${unit.logo_file_id}/content`" alt="" />
                {{ unit.name }}
              </component>
            </li>
          </ul>
        </template>
      </article>
    </template>

    <!-- 公开会议分页列表视图 -->
    <template v-else>
      <ul class="public-list">
        <li v-for="item in items" :key="item.id">
          <h3><a :href="`#conference/${item.id}`">{{ item.name }}</a></h3>
          <p class="summary">{{ item.introduction }}</p>
          <p class="form-hint">
            {{ formatDate(item.starts_at) }} 至 {{ formatDate(item.ends_at) }}<br />{{ item.venue }}
          </p>
        </li>
      </ul>
      <p v-if="!busy && !error && !items.length" class="form-hint">当前没有可展示的会议。</p>
      <div v-if="total" class="actions">
        <span class="form-hint">共 {{ total }} 场 · 第 {{ page }} / {{ pages }} 页</span>
        <button class="secondary" :disabled="busy || page <= 1" @click="load(page - 1)">上一页</button>
        <button class="secondary" :disabled="busy || page >= pages" @click="load(page + 1)">下一页</button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.public-conferences { margin: 0; padding: 0; background: transparent; }
h3 { font-size: 20px; line-height: 1.5; overflow-wrap: anywhere; }
h4 { margin-bottom: 10px; }
.public-list { list-style: none; padding: 0; }
.public-list li { border-bottom: 1px solid #e9e9e9; padding: 10px 0; }
.summary { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
.content { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.8; }
.dates { font-size: 14px; }
.dates > div { display: grid; grid-template-columns: 140px 1fr; gap: 12px; padding: 8px 0; border-bottom: 1px solid #e9e9e9; }
.dates dt { color: #73787b; }
.dates dd { margin: 0; }
.organizations { list-style: none; padding: 0; }
.organizations li, .organizations li > :last-child { display: flex; align-items: center; gap: 12px; }
.organizations li { margin: 10px 0; }
.unit-logo { width: 40px; height: 40px; object-fit: contain; }
@media(max-width:540px) { .public-conferences { padding: 0; } .dates > div { grid-template-columns: 1fr; gap: 4px; } }
</style>
