<script setup>
import { computed, ref, watch } from 'vue'
import { request } from '../../api/client.js'
import { listMyConferences } from '../../api/conferences'
import ConferenceEditor from './ConferenceEditor.vue'
import ConferenceTimelineEditor from './ConferenceTimelineEditor.vue'
import ConferencePublication from './ConferencePublication.vue'
import ConferenceReviewers from './ConferenceReviewers.vue'
import AssignmentPlan from './AssignmentPlan.vue'
import ManagedRegistrations from '../registrations/ManagedRegistrations.vue'
import PortalContentManager from './PortalContentManager.vue'
import MailTasks from './MailTasks.vue'
import ProgramManager from './ProgramManager.vue'
import ScheduleManager from './ScheduleManager.vue'

const props = defineProps({ disabled: Boolean, refreshKey: { type: Number, default: 0 } })
const emit = defineEmits(['session-expired', 'busy'])
const editingId = ref('')
const timelineId = ref('')
const publicationId = ref('')
const reviewersId = ref('')
const assignmentId = ref('')
const registrationsId = ref('')
const scheduleId = ref('')
const programId = ref('')
const contentId = ref('')
const mailId = ref('')

// 把编辑请求状态交给账号组件，同步禁用退出等操作
function setEditorBusy(value) {
  emit('busy', value)
}

// 编辑保存或重新加载后，同步列表上的名称和发布状态
function updateItem(data) {
  const item = items.value.find(item => item.id === data.id)
  if (item) Object.assign(item, { name: data.name, is_published: data.is_published })
}

// 发布状态改变后，通知公开会议区域重新加载
function updatePublication(data) {
  updateItem(data)
  window.dispatchEvent(new Event('conference-publication-changed'))
}
const items = ref([])
const overview = ref(null), overviewId = ref('')
const page = ref(1)
const total = ref(0)
const loading = ref(false)
const error = ref('')
const pages = computed(() => Math.max(1, Math.ceil(total.value / 10)))
// 请求编号用于丢弃旧请求结果，防止刷新和翻页的响应相互覆盖
let requestId = 0

/**
 * 加载指定页的会议。targetPage从1开始，刷新失败时保留当前列表供重试。
 * 登录失效通知账号组件；其他错误显示在列表上方。
 */
async function load(targetPage = 1) {
  const currentId = ++requestId
  loading.value = true
  error.value = ''
  try {
    const result = await listMyConferences(targetPage)
    if (currentId !== requestId) return
    items.value = result.items
    page.value = result.page
    total.value = result.total
  } catch (failure) {
    if (currentId !== requestId) return
    if (failure.status === 401) emit('session-expired')
    else error.value = failure.message || '读取会议失败，请稍后重试。'
  } finally {
    if (currentId === requestId) loading.value = false
  }
}

// 统计按需读取，使用已有会议管理权限；失败保留列表供重试。
async function showOverview(conferenceId) {
  loading.value = true; error.value = ''
  try {
    overview.value = await request(`/manage/conferences/${conferenceId}/overview`)
    overviewId.value = conferenceId
  } catch (failure) { error.value = failure.message; if (failure.status === 401) emit('session-expired') }
  finally { loading.value = false }
}

// 初次显示及创建会议成功后，重新读取第一页
watch(() => props.refreshKey, () => load(), { immediate: true })
</script>

<template>
  <section class="managed-conferences" aria-label="我负责的会议" :aria-busy="loading">
    <div class="profile-heading">
      <h2>我负责的会议</h2>
      <button class="secondary" :disabled="disabled || loading" @click="load()">刷新列表</button>
    </div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="loading" class="form-hint" role="status">正在加载会议…</p>
    <ul v-if="items.length" class="conference-list">
      <li v-for="conference in items" :key="conference.id">
        <div><strong>{{ conference.name }}</strong><small>会议编号：{{ conference.id }}</small></div>
        <div class="conference-actions">
          <button class="secondary" :disabled="disabled || loading" @click="showOverview(conference.id)">阶段与待办</button>
          <button class="secondary" :disabled="disabled || loading || !!editingId || !!timelineId || !!publicationId || !!reviewersId || !!assignmentId || !!registrationsId || !!scheduleId || !!programId || !!contentId || !!mailId" @click="programId = conference.id">专题与报告</button>
          <button class="secondary" :disabled="disabled || loading || !!editingId || !!timelineId || !!publicationId || !!reviewersId || !!assignmentId || !!registrationsId || !!scheduleId || !!programId || !!contentId || !!mailId" @click="contentId = conference.id">公告与资料</button>
          <button class="secondary" :disabled="disabled || loading || !!editingId || !!timelineId || !!publicationId || !!reviewersId || !!assignmentId || !!registrationsId || !!scheduleId || !!programId || !!contentId || !!mailId" @click="mailId = conference.id">邮件状态</button>

          <button class="secondary" :disabled="disabled || loading || !!editingId || !!timelineId || !!publicationId || !!reviewersId || !!assignmentId || !!registrationsId || !!scheduleId || !!programId || !!contentId || !!mailId" @click="scheduleId = conference.id">日程安排</button>
          <button class="secondary" :disabled="disabled || loading || !!editingId || !!timelineId || !!publicationId || !!reviewersId || !!assignmentId || !!registrationsId || !!scheduleId || !!programId || !!contentId || !!mailId" @click="registrationsId = conference.id">参会报名</button>
          <span class="publication" :class="{ published: conference.is_published }">{{ conference.is_published ? '已发布' : '未发布' }}</span>
          <button class="secondary" :disabled="disabled || loading || !!editingId || !!timelineId || !!publicationId || !!reviewersId || !!assignmentId || !!registrationsId || !!scheduleId || !!programId || !!contentId || !!mailId" @click="assignmentId = conference.id">评审分配</button>
          <button class="secondary" :disabled="disabled || loading || !!editingId || !!timelineId || !!publicationId || !!reviewersId || !!assignmentId || !!registrationsId || !!scheduleId || !!programId || !!contentId || !!mailId" @click="reviewersId = conference.id">审稿人管理</button>
          <button class="secondary" :disabled="disabled || loading || !!editingId || !!timelineId || !!publicationId || !!reviewersId || !!assignmentId || !!registrationsId || !!scheduleId || !!programId || !!contentId || !!mailId" @click="editingId = conference.id">编辑资料</button>
          <button class="secondary" :disabled="disabled || loading || !!editingId || !!timelineId || !!publicationId || !!reviewersId || !!assignmentId || !!registrationsId || !!scheduleId || !!programId || !!contentId || !!mailId" @click="timelineId = conference.id">时间线配置</button>
          <button class="secondary" :disabled="disabled || loading || !!editingId || !!timelineId || !!publicationId || !!reviewersId || !!assignmentId || !!registrationsId || !!scheduleId || !!programId || !!contentId || !!mailId" @click="publicationId = conference.id">单位与发布</button>
        </div>
      </li>
    </ul>
    <p v-else-if="!loading && !error" class="form-hint">你目前没有负责的会议。被指定为会议管理员后，会议将显示在这里。</p>
    <div v-if="total > 0" class="conference-pagination">
      <span>共 {{ total }} 场 · 第 {{ page }} / {{ pages }} 页</span>
      <button class="secondary" :disabled="disabled || loading || page <= 1" @click="load(page - 1)">上一页</button>
      <button class="secondary" :disabled="disabled || loading || page >= pages" @click="load(page + 1)">下一页</button>
    </div>
    <section v-if="overview" class="overview" aria-label="会议阶段与待办">
      <h3>{{ items.find(item => item.id === overviewId)?.name }} · {{ overview.phase }}</h3>
      <p>论文 {{ overview.paper_count }} 篇 · 审稿分配缺额 {{ overview.assignment_shortage }} 个 · 待提交初审 {{ overview.initial_reviews_pending }} 份</p>
      <p>待检查定稿 {{ overview.finals_pending }} 份 · 有效报名 {{ overview.registration_count }} 人 · 待关注邮件 {{ overview.mail_attention }} 封</p>
      <button class="secondary" :disabled="loading || disabled" @click="showOverview(overviewId)">刷新统计</button>
    </section>
    <AssignmentPlan v-if="assignmentId" :key="assignmentId" :conference-id="assignmentId"
      @close="assignmentId = ''" @session-expired="emit('session-expired')" @busy="setEditorBusy" />
    <PortalContentManager v-if="contentId" :key="contentId" :conference-id="contentId" @close="contentId = ''" @busy="setEditorBusy" @session-expired="emit('session-expired')" />
    <MailTasks v-if="mailId" :key="mailId" :conference-id="mailId" @close="mailId = ''" @busy="setEditorBusy" @session-expired="emit('session-expired')" />
    <ProgramManager v-if="programId" :key="programId" :conference-id="programId"
      @close="programId = ''" @session-expired="emit('session-expired')" @busy="setEditorBusy" />
    <ScheduleManager v-if="scheduleId" :key="scheduleId" :conference-id="scheduleId"
      @close="scheduleId = ''" @session-expired="emit('session-expired')" @busy="setEditorBusy" />
    <ManagedRegistrations v-if="registrationsId" :key="registrationsId" :conference-id="registrationsId"
      @close="registrationsId = ''" @session-expired="emit('session-expired')" @busy="setEditorBusy" />
    <ConferenceEditor v-if="editingId" :key="editingId" :conference-id="editingId"
      @close="editingId = ''" @updated="updateItem" @session-expired="emit('session-expired')"
      @busy="setEditorBusy" />
    <ConferenceReviewers v-if="reviewersId" :key="reviewersId" :conference-id="reviewersId"
      @close="reviewersId = ''" @session-expired="emit('session-expired')" @busy="setEditorBusy" />
    <ConferenceTimelineEditor v-if="timelineId" :key="timelineId" :conference-id="timelineId"
      @close="timelineId = ''" @session-expired="emit('session-expired')" @busy="setEditorBusy" />
    <ConferencePublication v-if="publicationId" :key="publicationId" :conference-id="publicationId"
      @close="publicationId = ''" @updated="updatePublication" @session-expired="emit('session-expired')" @busy="setEditorBusy" />
  </section>
</template>

<style scoped>
.managed-conferences { margin-top: 28px; padding-top: 28px; border-top: 1px solid #dce3dc; }
.conference-list { list-style: none; padding: 0; margin: 18px 0; }
.conference-list li { padding: 18px 0; border-bottom: 1px solid #edf1ec; display: flex; align-items: flex-start; gap: 16px; justify-content: space-between; }
.conference-list li > div { min-width: 0; overflow-wrap: anywhere; }
.conference-list small { display: block; margin-top: 8px; color: #65746d; }
.publication { flex-shrink: 0; border-radius: 6px; padding: 4px 8px; font-size: 13px; background: #f2f0e8; color: #756127; }
.published { background: #edf7ef; color: #25724e; }
.conference-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 8px; }
.conference-pagination { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; font-size: 13px; }
.conference-pagination span { margin-right: auto; }
@media (max-width: 540px) { .conference-pagination span { width: 100%; } }
</style>
