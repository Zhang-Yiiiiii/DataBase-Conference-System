<script setup>
import { formatDateTime } from '../../utils/datetime.js'
import { onMounted, ref } from 'vue'
import { getPublicConference } from '../../api/portal'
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

const props = defineProps({ conferenceId: { type: String, required: true } })
const detail = ref(null)
const busy = ref(true)
const error = ref('')

// 会议详情文本区块映射（按当前栏目筛选展示）
const textFields = [
  ['introduction', '会议介绍'],
  ['call_for_papers', '征文说明'],
  ['writing_requirements', '论文写作要求'],
  ['venue', '会议地点'],
  ['accommodation_info', '住宿说明'],
  ['transport_info', '交通说明'],
]

// 切换会议时由 App 按会议编号重新挂载门户。
onMounted(async () => {
  try {
    detail.value = await getPublicConference(props.conferenceId)
  } catch (failure) {
    error.value = failure.message || '读取会议失败，请稍后重试。'
  } finally {
    busy.value = false
  }
})
</script>

<template>
  <section class="public-conferences" aria-label="公开会议" :aria-busy="busy">
    <!-- 加载与错误状态 -->
    <p v-if="busy" class="form-hint" role="status">正在加载会议…</p>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>

    <!-- 单场会议门户详情视图 -->
    <p><a href="#conferences">返回会议列表</a></p>
    <article v-if="detail">
      <h1>{{ detail.name }}</h1>
      <p class="form-hint">
        {{ formatDateTime(detail.starts_at, '待公布') }} 至 {{ formatDateTime(detail.ends_at, '待公布') }} · {{ detail.venue }}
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
            <dd>{{ formatDateTime(detail[key], '待公布') }}</dd>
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
  </section>
</template>

<style scoped>
.public-conferences { margin: 0; padding: 0; background: transparent; }
h3 { font-size: 20px; line-height: 1.5; overflow-wrap: anywhere; }
h4 { margin-bottom: 10px; }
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
