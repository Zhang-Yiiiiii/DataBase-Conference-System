<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { computed, ref, watch } from 'vue'
import { confirmAction } from '../../components/confirmation.js'
import { request } from '../../api/client.js'
import { getPublication } from '../../api/portal'
import { listMyConferences, getConferenceDetails } from '../../api/conferences'
import ConferenceEditor from './ConferenceEditor.vue'
import ConferenceTimelineEditor from './ConferenceTimelineEditor.vue'
import ConferencePublication from './ConferencePublication.vue'
import ConferenceReviewers from '../reviewers/ConferenceReviewers.vue'
import AssignmentPlan from '../assignments/AssignmentPlan.vue'
import ManagedPapers from '../papers/ManagedPapers.vue'
import ManagedRegistrations from '../registrations/ManagedRegistrations.vue'
import PortalContentManager from '../portal/PortalContentManager.vue'
import MailTasks from '../notifications/MailTasks.vue'
import ProgramManager from '../program/ProgramManager.vue'
import ScheduleManager from '../schedule/ScheduleManager.vue'

// 组件属性与事件
const props = defineProps({
  conferenceId: { type: String, default: '' },
  disabled: Boolean,
  refreshKey: { type: Number, default: 0 },
})
const emit = defineEmits(['session-expired', 'busy'])

// 各管理子模块对应的会议编号（非空时挂载该模块）
const editingId = ref('')
const timelineId = ref('')
const publicationId = ref('')
const reviewersId = ref('')
const assignmentId = ref('')
const papersId = ref('')
const registrationsId = ref('')
const scheduleId = ref('')
const programId = ref('')
const contentId = ref('')
const mailId = ref('')

// 会议列表、统计概览与分页状态
const items = ref([])
const overview = ref(null)
const overviewId = ref('')
const publication = ref(null)
const page = ref(1)
const total = ref(0)
const loading = ref(false)
const error = ref('')

// 当前激活的管理模块与表单脏状态
const activeModule = ref('')
const dirty = ref(false) // 表单发生输入或变更时置为 true，切换模块前提醒保存

// 请求编号用于丢弃旧请求结果，防止刷新和翻页的响应相互覆盖
let requestId = 0

// 管理模块元数据与侧栏分组
const modules = [
  ['overview', '阶段与待办'],
  ['papers', '论文管理'],
  ['assignment', '评审分配'],
  ['reviewers', '审稿人'],
  ['program', '专题与报告'],
  ['schedule', '会议日程'],
  ['registrations', '参会报名'],
  ['content', '公告与资料'],
  ['mail', '邮件状态'],
  ['editing', '会议资料'],
  ['timeline', '时间线'],
  ['publication', '单位与发布'],
]
const moduleGroups = [
  { title: '会议概况', names: ['overview'] },
  { title: '会议设置', names: ['editing', 'timeline', 'publication'] },
  { title: '投稿与评审', names: ['papers', 'reviewers', 'assignment'] },
  { title: '会议内容', names: ['program', 'schedule', 'content'] },
  { title: '参会与通知', names: ['registrations', 'mail'] },
]

// 计算属性
const pages = computed(() => Math.max(1, Math.ceil(total.value / 10)))
const activeTitle = computed(() => modules.find(([key]) => key === activeModule.value)?.[1] || '')

// 把编辑请求状态交给账号组件，同步禁用退出等操作
function setEditorBusy(value) {
  emit('busy', value)
}

// 编辑保存或重新加载后，同步列表上的名称和发布状态
function updateItem(data) {
  const item = items.value.find(item => item.id === data.id)
  if (item) Object.assign(item, { name: data.name, is_published: data.is_published })
  dirty.value = false
}

// 发布状态改变后，通知公开会议区域重新加载
function updatePublication(data) {
  updateItem(data)
  window.dispatchEvent(new Event('conference-publication-changed'))
}

/**
 * 加载指定页的会议。targetPage从1开始，刷新失败时保留当前列表供重试。
 * 登录失效通知账号组件；其他错误显示在列表上方。
 */
async function load(targetPage = 1) {
  const currentId = ++requestId
  loading.value = true
  error.value = ''

  try {
    const result = props.conferenceId
      ? { items: [(await getConferenceDetails(props.conferenceId)).data], page: 1, total: 1 }
      : await listMyConferences(targetPage)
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
  loading.value = true
  error.value = ''

  try {
    const [stats, status] = await Promise.all([
      request(`/manage/conferences/${conferenceId}/overview`),
      getPublication(conferenceId),
    ])
    overview.value = stats
    publication.value = status.data
    overviewId.value = conferenceId
  } catch (failure) {
    error.value = failure.message
    if (failure.status === 401) emit('session-expired')
  } finally {
    loading.value = false
  }
}

// 缺失项直接跳到对应栏目；各表单仍使用原来的保存和版本检查。
function requirementModule(label) {
  if (['会议介绍', '征文说明', '论文写作要求', '会议地点'].includes(label)) return 'editing'
  return label === '主办单位' ? 'publication' : 'timeline'
}

// 关闭当前子模块并切回阶段与待办概览
function closeModule() {
  openModule('overview', false)
}

/** 一次只显示一个管理模块，切换前提醒保存当前表单。 */
async function openModule(name, confirm = true) {
  if (name === activeModule.value) return
  if (
    confirm &&
    dirty.value &&
    activeModule.value &&
    activeModule.value !== 'overview' &&
    !await confirmAction('切换管理模块？请确认当前修改已经保存。')
  ) return

  dirty.value = false
  for (const field of [
    editingId, timelineId, publicationId, reviewersId, assignmentId,
    papersId, registrationsId, scheduleId, programId, contentId, mailId,
  ]) field.value = ''
  overview.value = null
  activeModule.value = name

  const id = props.conferenceId
  if (name === 'overview') {
    await showOverview(id)
    return
  }

  const fields = {
    editing: editingId,
    timeline: timelineId,
    publication: publicationId,
    reviewers: reviewersId,
    assignment: assignmentId,
    papers: papersId,
    registrations: registrationsId,
    schedule: scheduleId,
    program: programId,
    content: contentId,
    mail: mailId,
  }
  fields[name].value = id
}

// 初次显示及创建会议成功后，重新读取第一页
watch(() => props.refreshKey, async () => {
  await load()
  if (props.conferenceId && items.value.length) await openModule('overview', false)
}, { immediate: true })
</script>

<template>
  <section class="managed-conferences" aria-label="我负责的会议" :aria-busy="loading">
    <!-- 面包屑与标题 -->
    <p class="breadcrumb"><a href="#home">首页</a> / <a href="#manage">会议管理</a></p>
    <h2>{{ conferenceId ? (items[0]?.name || '会议管理') : '我负责的会议' }}</h2>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="loading" role="status">正在加载会议…</p>

    <!-- 会议列表视图（未指定具体会议时） -->
    <template v-if="!conferenceId">
      <ul class="conference-cards">
        <li v-for="conference in items" :key="conference.id">
          <div>
            <a class="conference-title" :href="`#manage/${conference.id}`">{{ conference.name }}</a>
            <p class="form-hint">
              {{ conference.is_published ? '进入会议管理后台 · 可查看公开门户 →' : '进入阶段与待办、补充发布资料 →' }}
            </p>
          </div>
          <span class="status-badge" :class="{ published: conference.is_published }">
            ● {{ conference.is_published ? '已发布' : '未发布（筹备中）' }}
          </span>
        </li>
      </ul>
      <p v-if="!loading && !items.length && !error">你目前没有负责的会议。</p>
      <div v-if="total > 10" class="actions">
        <button class="secondary" :disabled="disabled || loading || page <= 1" @click="load(page - 1)">上一页</button>
        <span>第 {{ page }} / {{ pages }} 页</span>
        <button class="secondary" :disabled="disabled || loading || page >= pages" @click="load(page + 1)">下一页</button>
      </div>
    </template>

    <!-- 单场会议顶部公开状态栏 -->
    <template v-else-if="items.length">
      <p class="portal-status">
        <a v-if="items[0].is_published" :href="`#conference/${conferenceId}`">查看公开门户 →</a>
        <span class="status-badge" :class="{ published: items[0].is_published }">
          ● {{ items[0].is_published ? '已发布' : '未发布（筹备中）' }}
        </span>
      </p>
    </template>

    <!-- 单场会议管理工作台 -->
    <div v-if="conferenceId && items.length" class="management-layout">
      <!-- 左侧模块导航 -->
      <nav class="management-nav" aria-label="会议管理模块">
        <div v-for="group in moduleGroups" :key="group.title">
          <p>{{ group.title }}</p>
          <template v-for="[name, label] in modules" :key="name">
            <button
              v-if="group.names.includes(name)"
              :class="{ active: activeModule === name }"
              :aria-current="activeModule === name ? 'page' : undefined"
              :disabled="disabled || loading"
              @click="openModule(name)"
            >
              {{ label }}
            </button>
          </template>
        </div>
      </nav>

      <!-- 右侧当前模块内容区 -->
      <div class="management-content" :aria-label="activeTitle" @input="dirty = true" @change="dirty = true">
        <p v-if="!activeModule" class="empty-state">请选择管理栏目。</p>

        <!-- 阶段与待办概览 -->
        <section v-if="overview" class="overview" aria-label="会议阶段与待办">
          <div class="refresh-heading">
            <h3>阶段与待办 · {{ overview.phase }}</h3>
            <RefreshButton label="刷新统计" :busy="loading" :disabled="loading || disabled" @click="showOverview(overviewId)" />
          </div>
          <ul class="overview-tasks">
            <li
              v-for="[label, count, target] in [
                ['论文', overview.paper_count, 'papers'],
                ['审稿分配缺额', overview.assignment_shortage, 'assignment'],
                ['待提交初审', overview.initial_reviews_pending, 'papers'],
                ['待检查定稿', overview.finals_pending, 'papers'],
                ['有效报名', overview.registration_count, 'registrations'],
                ['待关注邮件', overview.mail_attention, 'mail']
              ]"
              :key="label"
            >
              <button :disabled="disabled || loading" @click="openModule(target)">
                <span>{{ label }}</span>
                <strong :class="{ zero: !count }">{{ count }}</strong>
                <span aria-hidden="true">→</span>
              </button>
            </li>
          </ul>

          <!-- 未发布会议的发布准备清单 -->
          <section v-if="publication && !publication.is_published" class="publication-checklist" aria-label="会议发布清单">
            <h4>发布准备</h4>
            <p v-if="publication.missing_fields.length" class="form-hint">
              待补充 {{ publication.missing_fields.length }} 项
            </p>
            <ul>
              <li v-for="field in publication.missing_fields" :key="field">
                <button class="text-button" :disabled="disabled || loading" @click="openModule(requirementModule(field))">
                  {{ field }} <span aria-hidden="true">→</span>
                </button>
              </li>
            </ul>
            <p v-if="!publication.missing_fields.length">必填资料已齐全。</p>
            <button :disabled="disabled || loading" @click="openModule('publication')">
              {{ publication.missing_fields.length ? '单位与发布' : '前往发布' }}
            </button>
          </section>
        </section>

        <!-- 各业务管理子模块 -->
        <ManagedPapers
          v-if="papersId"
          :key="papersId"
          :conference-id="papersId"
          @busy="setEditorBusy"
          @session-expired="emit('session-expired')"
        />
        <AssignmentPlan
          v-if="assignmentId"
          :key="assignmentId"
          :conference-id="assignmentId"
          @close="closeModule"
          @session-expired="emit('session-expired')"
          @busy="setEditorBusy"
        />
        <PortalContentManager
          v-if="contentId"
          :key="contentId"
          :conference-id="contentId"
          @close="closeModule"
          @busy="setEditorBusy"
          @session-expired="emit('session-expired')"
        />
        <MailTasks
          v-if="mailId"
          :key="mailId"
          :conference-id="mailId"
          @close="closeModule"
          @busy="setEditorBusy"
          @session-expired="emit('session-expired')"
        />
        <ProgramManager
          v-if="programId"
          :key="programId"
          :conference-id="programId"
          @close="closeModule"
          @session-expired="emit('session-expired')"
          @busy="setEditorBusy"
        />
        <ScheduleManager
          v-if="scheduleId"
          :key="scheduleId"
          :conference-id="scheduleId"
          @close="closeModule"
          @session-expired="emit('session-expired')"
          @busy="setEditorBusy"
        />
        <ManagedRegistrations
          v-if="registrationsId"
          :key="registrationsId"
          :conference-id="registrationsId"
          @close="closeModule"
          @session-expired="emit('session-expired')"
          @busy="setEditorBusy"
        />
        <ConferenceEditor
          v-if="editingId"
          :key="editingId"
          :conference-id="editingId"
          @close="closeModule"
          @updated="updateItem"
          @session-expired="emit('session-expired')"
          @busy="setEditorBusy"
        />
        <ConferenceReviewers
          v-if="reviewersId"
          :key="reviewersId"
          :conference-id="reviewersId"
          @close="closeModule"
          @session-expired="emit('session-expired')"
          @busy="setEditorBusy"
        />
        <ConferenceTimelineEditor
          v-if="timelineId"
          :key="timelineId"
          :conference-id="timelineId"
          @close="closeModule"
          @session-expired="emit('session-expired')"
          @busy="setEditorBusy"
        />
        <ConferencePublication
          v-if="publicationId"
          :key="publicationId"
          :conference-id="publicationId"
          @close="closeModule"
          @navigate="openModule"
          @updated="updatePublication"
          @session-expired="emit('session-expired')"
          @busy="setEditorBusy"
        />
      </div>
    </div>
  </section>
</template>

<style scoped>
.managed-conferences { margin-top: 0; }
.portal-status { display: flex; align-items: center; gap: 12px; margin: 10px 0 0; }
.conference-cards { list-style: none; padding: 0; margin: 18px 0; display: grid; gap: 12px; }
.conference-cards li { padding: 16px 20px; border: 1px solid #e3e6e8; border-radius: 6px; background: #fff; display: flex; align-items: center; gap: 16px; justify-content: space-between; }
.conference-cards li:hover { border-color: #c9ced1; }
.conference-cards .conference-title { font-size: 19px; font-weight: 600; color: #333d43; }
.conference-cards .form-hint { margin: 4px 0 0; font-size: 13px; }
.conference-list { list-style: none; padding: 0; margin: 18px 0; }
.conference-list li { padding: 18px 0; border-bottom: 1px solid #e9e9e9; display: flex; align-items: flex-start; gap: 16px; justify-content: space-between; }
.conference-list li > div { min-width: 0; overflow-wrap: anywhere; }
.conference-list small { display: block; margin-top: 8px; color: #73787b; }
.publication { flex-shrink: 0; border-radius: 6px; padding: 4px 8px; font-size: 13px; background: #f2f0e8; color: #756127; }
.published { background: #edf7ef; color: #25724e; }
.conference-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 8px; }
.conference-pagination { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; font-size: 13px; }
.conference-pagination span { margin-right: auto; }
@media (max-width: 540px) { .conference-pagination span { width: 100%; } }
</style>
