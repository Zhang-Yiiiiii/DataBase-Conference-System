<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { nextTick, ref, watch } from 'vue'
import { listReviewTasks, getReviewPaper, reviewFileUrl, listNotifications, readNotification } from '../../api/reviews.js'
import InitialReviewEditor from './InitialReviewEditor.vue'
import ReassessmentEditor from './ReassessmentEditor.vue'
import DiscussionPanel from './DiscussionPanel.vue'
import { reviewStatusLabels } from './initialForm.js'
import PaperTitle from '../papers/PaperTitle.vue'
import { paperTypes } from '../papers/form.js'

import { conferencePage } from '../../api/catalog.js'
const props = defineProps({ disabled: Boolean, messagesOnly: Boolean, conferenceId: { type: String, default: '' } })
const fetchTasks = (page = 1) => props.conferenceId ? conferencePage('/me/review-tasks', props.conferenceId, page) : listReviewTasks(page)
const emit = defineEmits(['busy', 'session-expired'])
const tasks = ref({ items: [], total: 0, page: 1 })
const messages = ref({ items: [], total: 0, unread_count: 0, page: 1 })
const selected = ref(null)
const initialTask = ref(null)
const reassessmentTask = ref(null)

function reassessmentUpdated(taskId) {
  const task = tasks.value.items.find(item => item.id === taskId)
  if (task) task.reassessment_submitted = true
}
const discussionTask = ref(null)
const workspace = ref(null)
let pendingScroll = ''
// 打开评价表或论文后定位到内容，避免在长任务列表下面寻找。
watch([initialTask, discussionTask, reassessmentTask, selected], async (values, previous) => {
  const selectors = ['.initial-editor', '.discussion', '.reassessment', '.paper-detail']
  const changed = values.findIndex((value, index) => value && value !== previous[index])
  if (changed < 0) return
  pendingScroll = selectors[changed]
  await nextTick()
  workspace.value?.querySelector(pendingScroll)?.scrollIntoView({ block: 'start' })
})
// 评价表异步加载后高度才确定，再定位一次，使标题出现在视野顶部。
watch(() => props.disabled, async disabled => {
  if (disabled || !pendingScroll) return
  await nextTick()
  workspace.value?.querySelector(pendingScroll)?.scrollIntoView({ block: 'start' })
  pendingScroll = ''
})

function reviewUpdated(result) {
  const task = tasks.value.items.find(item => item.id === result.taskId)
  if (task) task.review_status = result.status
}
function editorBusy(value) { emit('busy', value) }
const busy = ref(false)
const error = ref('')
let started = false

// 统一同步父组件的忙碌状态；失败保留列表，登录失效交给账号页面。
async function run(action) {
  if (busy.value || props.disabled) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  try { await action() }
  catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '读取失败，请稍后重试。'
  } finally { busy.value = false; emit('busy', false) }
}

function loadTasks(page = 1) {
  return run(async () => { tasks.value = await fetchTasks(page) })
}
function loadMessages(page = 1) {
  return run(async () => { messages.value = await listNotifications(page) })
}

// 查看时重新请求详情，撤稿等变化由后端即时核对，清除上一份论文内容。
function openPaper(taskId) {
  return run(async () => {
    selected.value = null
    selected.value = await getReviewPaper(taskId)
  })
}

// 已读更新成功后替换当前消息，未读总数只在第一次标记时减少。
function markRead(message) {
  return run(async () => {
    const saved = await readNotification(message.id)
    if (!message.read_at) messages.value.unread_count = Math.max(0, messages.value.unread_count - 1)
    Object.assign(message, saved)
  })
}

function formatTime(value) { return new Date(value).toLocaleString() }

watch(() => props.disabled, disabled => {
  if (!disabled && !started) {
    started = true
    run(async () => {
      if (props.messagesOnly) messages.value = await listNotifications()
      else tasks.value = await fetchTasks()
    })
  }
}, { immediate: true })
</script>

<template>
  <section ref="workspace" class="review-workspace" aria-label="评审工作台" :aria-busy="busy">
    <p class="breadcrumb"><a href="#home">首页</a> / {{ messagesOnly ? '站内消息' : '审稿工作台' }}</p>
    <template v-if="!messagesOnly">
    <div class="refresh-heading"><h2>{{ tasks.items[0]?.conference_name && conferenceId ? tasks.items[0].conference_name : '我的评审任务' }}</h2><RefreshButton label="刷新任务" :busy="busy" :disabled="busy || disabled" @click="loadTasks(tasks.page)" /></div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>

    <p v-if="!tasks.total">暂无已开放的评审任务。</p>
    <ul class="task-list">
      <li v-for="task in tasks.items" :key="task.id">
        <div class="task-top"><PaperTitle :paper="task" tag="strong" show-number /><span>{{ task.stopped ? '已停止' : '已开放' }}</span></div>
        <p>{{ task.conference_name }} · 审稿代号 {{ task.anonymous_code }}</p>
        <p>初审截止：{{ formatTime(task.due_at) }}</p>
        <p class="form-hint">初审：{{ reviewStatusLabels[task.review_status] }} · 复评：{{ task.reassessment_submitted ? '已提交' : '未提交' }}</p>
        <button class="secondary" :disabled="busy || disabled || task.stopped" @click="openPaper(task.id)">查看论文</button>
        <button class="secondary" :disabled="busy || disabled || !!initialTask" @click="initialTask = task.id">填写 / 查看初审</button>
        <button class="secondary" :disabled="busy || disabled || !!discussionTask || task.review_status !== 'submitted'" @click="discussionTask = task.id">查看讨论</button>
        <button class="secondary" :disabled="busy || disabled || !!reassessmentTask" @click="reassessmentTask = task.id">填写 / 查看复评</button>
      </li>
    </ul>
    <div v-if="tasks.total" class="actions">
      <span>共 {{ tasks.total }} 项</span>
      <button class="secondary" :disabled="busy || disabled || tasks.page <= 1" @click="loadTasks(tasks.page - 1)">上一页</button>
      <button class="secondary" :disabled="busy || disabled || tasks.page * 10 >= tasks.total" @click="loadTasks(tasks.page + 1)">下一页</button>
    </div>

    <InitialReviewEditor v-if="initialTask" :key="initialTask" :task-id="initialTask" :disabled="busy || disabled"
      @busy="editorBusy" @session-expired="emit('session-expired')" @updated="reviewUpdated" @close="initialTask = null" />
    <DiscussionPanel v-if="discussionTask" :key="discussionTask" :task-id="discussionTask" :disabled="busy || disabled" @busy="editorBusy" @session-expired="emit('session-expired')" @close="discussionTask = null" />
    <ReassessmentEditor v-if="reassessmentTask" :key="reassessmentTask" :task-id="reassessmentTask" :disabled="busy || disabled" @busy="editorBusy" @session-expired="emit('session-expired')" @updated="reassessmentUpdated" @close="reassessmentTask = null" />
    <article v-if="selected" class="paper-detail">
      <div class="task-top"><h4>{{ selected.task.paper_number }} · {{ selected.task.title_zh }}</h4><button class="secondary" @click="selected = null">关闭论文</button></div>
      <p>论文类型：{{ paperTypes[selected.paper_type] || selected.paper_type }}</p>
      <h5>中文摘要</h5><p class="text-content">{{ selected.abstract_zh }}</p>
      <h5>英文摘要</h5><p class="text-content">{{ selected.abstract_en }}</p>
      <p>关键词：{{ selected.keywords.map(item => `${item.keyword_zh} / ${item.keyword_en}`).join('；') }}</p>
      <div class="actions">
        <a :href="reviewFileUrl(selected.task.id, selected.body.id)" target="_blank" rel="noopener">预览正文</a>
        <a :href="reviewFileUrl(selected.task.id, selected.body.id, true)">下载正文</a>
      </div>
      <h5>补充材料</h5>
      <p v-if="!selected.attachments.length">无补充材料。</p>
      <ul><li v-for="file in selected.attachments" :key="file.id"><a :href="reviewFileUrl(selected.task.id, file.id, true)">{{ file.name }}</a>（{{ Math.ceil(file.size_bytes / 1024) }} KB）</li></ul>
    </article>

    </template>
    <template v-if="messagesOnly">
    <article v-if="selected" class="paper-detail"><button class="secondary" @click="selected = null">关闭论文</button><PaperTitle :key="selected.task.id" :paper="selected.task" tag="h3" /><p>{{ selected.abstract_zh }}</p><a :href="reviewFileUrl(selected.task.id, selected.body.id)" target="_blank" rel="noopener">预览正文</a></article>
    <p v-if="error" role="alert" class="form-error">{{ error }}</p>
    <div class="refresh-heading"><h3>站内消息 <small>未读 {{ messages.unread_count }}</small></h3><RefreshButton label="刷新消息" :busy="busy" :disabled="busy || disabled" @click="loadMessages(messages.page)" /></div>

    <p v-if="!messages.total">暂无消息。</p>
    <ul class="task-list">
      <li v-for="message in messages.items" :key="message.id">
        <div class="task-top"><strong>{{ message.title }}</strong><span>{{ message.read_at ? '已读' : '未读' }}</span></div>
        <p class="text-content">{{ message.content }}</p><small>{{ formatTime(message.created_at) }}</small>
        <div class="actions">
          <button v-if="message.task_id" class="secondary" :disabled="busy || disabled" @click="openPaper(message.task_id)">查看任务论文</button>
          <button v-if="!message.read_at" class="secondary" :disabled="busy || disabled" @click="markRead(message)">标记已读</button>
        </div>
      </li>
    </ul>
    <div v-if="messages.total" class="actions">
      <span>共 {{ messages.total }} 条</span>
      <button class="secondary" :disabled="busy || disabled || messages.page <= 1" @click="loadMessages(messages.page - 1)">上一页</button>
      <button class="secondary" :disabled="busy || disabled || messages.page * 10 >= messages.total" @click="loadMessages(messages.page + 1)">下一页</button>
    </div>
    </template>
  </section>
</template>

<style scoped>
.review-workspace { margin-top: 28px; border-top: 1px solid #e3e3e3; padding-top: 16px; }
.task-list { list-style: none; padding: 0; }
.task-list > li, .paper-detail { border-bottom: 1px solid #e3e3e3; padding: 20px 0; margin: 0; }
.task-top { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 12px; }
.text-content { white-space: pre-wrap; overflow-wrap: anywhere; }
h4 { margin: 0; }
h5 { font-size: 1rem; margin-bottom: 8px; }
small { color: #687177; font-weight: normal; }
</style>
