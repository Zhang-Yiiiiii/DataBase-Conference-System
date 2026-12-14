<script setup>
import { formatDateTime } from '../../utils/datetime.js'
import Pagination from '../../components/Pagination.vue'
import { useRequest } from '../../utils/useRequest.js'
import RefreshButton from '../../components/RefreshButton.vue'
import { nextTick, ref, watch } from 'vue'
import { listReviewTasks, getReviewPaper, reviewFileUrl } from '../../api/reviews.js'
import InitialReviewEditor from './InitialReviewEditor.vue'
import ReassessmentEditor from './ReassessmentEditor.vue'
import DiscussionPanel from './DiscussionPanel.vue'
import { reviewStatusLabels } from './initialForm.js'
import PaperTitle from '../papers/PaperTitle.vue'
import { paperTypes } from '../papers/form.js'
import { conferencePage } from '../../api/catalog.js'

// 组件属性与事件
const props = defineProps({
  disabled: Boolean,
  conferenceId: { type: String, default: '' },
})
const emit = defineEmits(['busy', 'session-expired'])

// 按是否指定会议选择评审任务分页接口
const fetchTasks = (page = 1) => props.conferenceId
  ? conferencePage('/me/review-tasks', props.conferenceId, page)
  : listReviewTasks(page)

// 列表数据、展开面板及页面交互状态
const tasks = ref({ items: [], total: 0, page: 1 })
const selected = ref(null) // 当前展开预览的论文详情
const initialTask = ref(null)
const reassessmentTask = ref(null)
const discussionTask = ref(null)
const workspace = ref(null)
const openEditors = ref([]) // 当前挂载的内嵌表单实例（最多一个）
const { busy, error, run } = useRequest(props, emit)
let pendingScroll = ''
let started = false

// 打开评价表或论文后定位到当前任务项顶部，同时展示任务标题和展开内容。
watch([initialTask, discussionTask, reassessmentTask, selected], async (values, previous) => {
  const selectors = ['.initial-editor', '.discussion', '.reassessment', '.paper-detail']
  const changed = values.findIndex((value, index) => value && value !== previous[index])
  if (changed < 0) return

  pendingScroll = selectors[changed]
  await nextTick()
  const el = workspace.value?.querySelector(pendingScroll)
  ;(el?.closest('li') || el)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
})

// 评价表异步加载后高度才确定，再定位一次，使任务项和评价表完整出现在视野内。
watch(() => props.disabled, async disabled => {
  if (disabled || !pendingScroll) return

  await nextTick()
  const el = workspace.value?.querySelector(pendingScroll)
  ;(el?.closest('li') || el)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  pendingScroll = ''
})

// 同步更新本地任务列表中的初审与复评提交状态
function reviewUpdated(result) {
  const task = tasks.value.items.find(item => item.id === result.taskId)
  if (task) task.review_status = result.status
}

function reassessmentUpdated(taskId) {
  const task = tasks.value.items.find(item => item.id === taskId)
  if (task) task.reassessment_submitted = true
}

function editorBusy(value) {
  emit('busy', value)
}

// 加载评审任务分页列表
function loadTasks(page = 1) {
  return run(async () => {
    tasks.value = await fetchTasks(page)
  })
}

// 查看时重新请求详情，再次点击同一篇则收起；撤稿等变化由后端即时核对。
function openPaper(taskId) {
  if (selected.value?.task?.id === taskId) {
    selected.value = null
    return
  }
  return run(async () => {
    selected.value = null
    selected.value = await getReviewPaper(taskId)
  })
}

// 切换当前任务的初审、讨论或复评展开面板，同一时间只展开一个面板。
async function togglePanel(kind, taskId) {
  const target = { initial: initialTask, discussion: discussionTask, reassessment: reassessmentTask }[kind]
  const next = target.value === taskId ? null : taskId

  // 表单位于任务列表内，同时只挂载一个；收起和切换都先检查未保存的输入。
  const editor = openEditors.value[0]
  if (editor && !await editor.close()) return
  target.value = next
}

// 登录状态恢复后再加载任务。
watch(() => props.disabled, disabled => {
  if (!disabled && !started) {
    started = true
    loadTasks()
  }
}, { immediate: true })
</script>

<template>
  <section ref="workspace" class="review-workspace" aria-label="评审工作台" :aria-busy="busy">
    <!-- 面包屑导航 -->
    <p class="breadcrumb"><a href="#home">首页</a> / 审稿工作台</p>
    <div class="refresh-heading">
      <h2>{{ tasks.items[0]?.conference_name && conferenceId ? tasks.items[0].conference_name : '我的评审任务' }}</h2>
      <RefreshButton label="刷新任务" :busy="busy" :disabled="busy || disabled" @click="loadTasks(tasks.page)" />
    </div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>

    <p v-if="!tasks.total">暂无已开放的评审任务。</p>
    <ul class="task-list">
      <li v-for="task in tasks.items" :key="task.id">
        <!-- 任务标题与状态徽标 -->
        <div class="task-top">
          <PaperTitle :paper="task" tag="strong" show-number />
          <div class="task-badges">
            <span class="status-badge" :class="{ published: task.review_status === 'submitted' }">
              初审{{ reviewStatusLabels[task.review_status] }}
            </span>
            <span class="status-badge" :class="{ published: task.reassessment_submitted }">
              复评{{ task.reassessment_submitted ? '已提交' : '待提交' }}
            </span>
            <span class="status-badge" :class="task.stopped ? 'muted' : 'published'">
              {{ task.stopped ? '已停止' : '已开放' }}
            </span>
          </div>
        </div>

        <p class="task-meta">
          {{ task.conference_name }} · 审稿代号 {{ task.anonymous_code }} · 初审截止：{{ formatDateTime(task.due_at) }}
        </p>

        <!-- 任务操作按钮 -->
        <div class="task-actions">
          <button
            :class="selected?.task?.id === task.id ? 'active-secondary' : 'secondary'"
            :disabled="busy || disabled || task.stopped"
            @click="openPaper(task.id)"
          >
            {{ selected?.task?.id === task.id ? '▼ 收起论文' : '查看论文' }}
          </button>
          <button
            :class="initialTask === task.id ? 'active-secondary' : (task.review_status !== 'submitted' ? '' : 'secondary')"
            :disabled="busy || disabled"
            @click="togglePanel('initial', task.id)"
          >
            {{ initialTask === task.id ? '▼ 收起初审表' : '填写 / 查看初审' }}
          </button>
          <button
            :class="discussionTask === task.id ? 'active-secondary' : 'secondary'"
            :disabled="busy || disabled || task.review_status !== 'submitted'"
            :title="task.review_status !== 'submitted' ? '请先正式提交初审评价表后再查看讨论' : undefined"
            @click="togglePanel('discussion', task.id)"
          >
            {{ discussionTask === task.id ? '▼ 收起讨论' : '查看讨论' }}
          </button>
          <button
            :class="reassessmentTask === task.id ? 'active-secondary' : (task.review_status === 'submitted' && !task.reassessment_submitted ? '' : 'secondary')"
            :disabled="busy || disabled"
            @click="togglePanel('reassessment', task.id)"
          >
            {{ reassessmentTask === task.id ? '▼ 收起复评' : '填写 / 查看复评' }}
          </button>
        </div>

        <!-- 展开的论文详情抽屉 -->
        <article v-if="selected?.task?.id === task.id" class="paper-detail inline-drawer">
          <p>论文类型：{{ paperTypes[selected.paper_type] || selected.paper_type }}</p>
          <h5>中文摘要</h5>
          <p class="text-content">{{ selected.abstract_zh }}</p>
          <h5>英文摘要</h5>
          <p class="text-content">{{ selected.abstract_en }}</p>
          <p>关键词：{{ selected.keywords.map(item => `${item.keyword_zh} / ${item.keyword_en}`).join('；') }}</p>
          <div class="actions">
            <a :href="reviewFileUrl(selected.task.id, selected.body.id)" target="_blank" rel="noopener">预览正文</a>
            <a :href="reviewFileUrl(selected.task.id, selected.body.id, true)">下载正文</a>
          </div>
          <h5>补充材料</h5>
          <p v-if="!selected.attachments.length">无补充材料。</p>
          <ul>
            <li v-for="file in selected.attachments" :key="file.id">
              <a :href="reviewFileUrl(selected.task.id, file.id, true)">{{ file.name }}</a>（{{ Math.ceil(file.size_bytes / 1024) }} KB）
            </li>
          </ul>
        </article>

        <!-- 内嵌初审、讨论、复评面板（同一时间仅挂载一个） -->
        <InitialReviewEditor
          ref="openEditors"
          v-if="initialTask === task.id"
          :key="initialTask"
          :task-id="initialTask"
          :disabled="busy || disabled"
          @busy="editorBusy"
          @session-expired="emit('session-expired')"
          @updated="reviewUpdated"
          @close="initialTask = null"
        />
        <DiscussionPanel
          ref="openEditors"
          v-if="discussionTask === task.id"
          :key="discussionTask"
          :task-id="discussionTask"
          :disabled="busy || disabled"
          @busy="editorBusy"
          @session-expired="emit('session-expired')"
          @close="discussionTask = null"
        />
        <ReassessmentEditor
          ref="openEditors"
          v-if="reassessmentTask === task.id"
          :key="reassessmentTask"
          :task-id="reassessmentTask"
          :disabled="busy || disabled"
          @busy="editorBusy"
          @session-expired="emit('session-expired')"
          @updated="reassessmentUpdated"
          @close="reassessmentTask = null"
        />
      </li>
    </ul>

    <Pagination :page="tasks.page" :total="tasks.total" :disabled="busy || disabled" @change="loadTasks" />
  </section>
</template>

<style scoped>
.review-workspace { margin-top: 0; }
.task-list { list-style: none; padding: 0; }
.task-list > li { border-bottom: 1px solid #e3e3e3; padding: 20px 0; margin: 0; }
.task-top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; }
.task-badges { display: flex; flex-wrap: wrap; gap: 6px; }
.task-meta { color: #687177; font-size: 14px; margin: 8px 0 12px; }
.task-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.active-secondary { background: #fdf3f1; border-color: #8b1d16; color: #8b1d16; font-weight: 600; }
.active-secondary:hover { background: #fae6e2; }
.inline-drawer, :deep(.initial-editor), :deep(.discussion), :deep(.reassessment) { margin-top: 16px; padding: 18px 20px; border: 1px solid #dec3be; border-left: 4px solid #8b1d16; border-radius: 4px; background: #fffdfb; }
.text-content { white-space: pre-wrap; overflow-wrap: anywhere; }
h5 { font-size: 1rem; margin-bottom: 8px; }
</style>
