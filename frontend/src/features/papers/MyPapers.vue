<script setup>
import { computed, ref, watch } from 'vue'
import { listMyPapers, getMyPaper, deletePaper, withdrawPaper } from '../../api/papers.js'
import { listPublicConferences, getPublicConference } from '../../api/portal.js'
import PaperRegistration from './PaperRegistration.vue'
import PaperDetail from './PaperDetail.vue'
import PaperReviews from '../reviews/PaperReviews.vue'
import DecisionPanel from '../reviews/DecisionPanel.vue'
import { paperTypes } from './form.js'

import { conferencePage } from '../../api/catalog.js'

const props = defineProps({ conferenceId: { type: String, default: '' }, profile: { type: Object, required: true }, disabled: Boolean })
const emit = defineEmits(['busy', 'session-expired'])
const result = ref({ items: [], total: 0, page: 1 })
const conferences = ref({ items: [], total: 0, page: 1 })
const choosing = ref(false)
const selected = ref(null)
const editingPaper = ref(null)
const editingEtag = ref('')
const editGeneration = ref(0)
const detail = ref(null)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const closing = ref('')
const closingEtag = ref('')
const withdrawalReason = ref('')
let started = false
const loadPapers = (page = 1) => props.conferenceId ? conferencePage('/me/papers', props.conferenceId, page) : listMyPapers(page)
const conferenceName = computed(() => result.value.items[0]?.conference_name || '')

// 统一报告请求忙碌状态，避免父页面在登记期间退出登录或提交其他表单
function setBusy(value) { busy.value = value; emit('busy', value) }

/** action为列表、会议选择或详情查询；失败保留已有表单，登录失效通知父组件。 */
async function run(action, value = 1) {
  if (busy.value || props.disabled) return
  setBusy(true)
  error.value = ''
  try {
    closing.value = ''
    if (action === 'list') result.value = await loadPapers(value)
    if (action === 'choose') { conferences.value = await listPublicConferences(value); choosing.value = true }
    if (action === 'select') {
      const conference = await getPublicConference(value)
      const now = Date.now()
      if (!conference.submission_opens_at || !conference.abstract_due_at || now < Date.parse(conference.submission_opens_at) || now >= Date.parse(conference.abstract_due_at)) throw new Error('该会议当前不在新论文登记时间内。')
      selected.value = conference
      editingPaper.value = null
      editingEtag.value = ''
      choosing.value = false
      detail.value = null
      notice.value = ''
    }
    if (action === 'detail') { detail.value = null; detail.value = (await getMyPaper(value)).data }
    if (action === 'delete' || action === 'withdraw') {
      const latest = await getMyPaper(value)
      detail.value = latest.data
      closingEtag.value = latest.etag
      if (!(action === 'delete' ? latest.data.can_delete : latest.data.can_withdraw)) throw new Error('当前阶段不允许该操作，请查看最新详情。')
      closing.value = action
      withdrawalReason.value = ''
    }
    if (action === 'edit') {
      const result = await getMyPaper(value)
      if (!result.data.can_edit) {
        detail.value = result.data
        selected.value = null
        throw new Error('当前论文已不可修改，请查看最新详情。')
      }
      editingPaper.value = result.data
      editingEtag.value = result.etag
      editGeneration.value++
      selected.value = { ...result.data, id: result.data.conference_id, name: result.data.conference_name }
      notice.value = ''
    }
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '加载失败，请重试。'
  } finally { setBusy(false) }
}

/** 用户确认后执行删除或撤稿；失败保留原因，成功与列表刷新分别处理。 */
async function confirmClose() {
  if (busy.value || props.disabled || !closing.value) return
  setBusy(true)
  error.value = ''
  try {
    if (closing.value === 'delete') {
      await deletePaper(detail.value.id, closingEtag.value)
      detail.value = null
      notice.value = '论文已删除，原编号保留。'
    } else {
      detail.value = (await withdrawPaper(detail.value.id, withdrawalReason.value, closingEtag.value)).data
      notice.value = '论文已撤稿，原稿和已有评审记录保留。'
    }
    closing.value = ''
    try { result.value = await loadPapers(1) }
    catch { error.value = '操作已完成，列表刷新失败，请点击刷新论文。' }
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '操作失败，请重试。'
  } finally { setBusy(false) }
}

/** 登记成功立即显示返回详情，再刷新列表；列表刷新失败不会让用户重复登记。 */
async function registered(paper) {
  selected.value = null
  detail.value = paper
  notice.value = `${editingPaper.value ? '修改已保存' : '登记成功'}，论文编号：${paper.paper_number}`
  editingPaper.value = null
  try { result.value = await loadPapers(1) }
  catch { error.value = '论文已登记，列表刷新失败，请点击刷新论文。' }
}

// 等父组件完成登录和资料加载后再取列表，避免首次挂载时被disabled跳过
watch(() => props.disabled, disabled => {
  if (!disabled && !started) { started = true; run('list') }
}, { immediate: true })
</script>

<template>
  <section class="my-papers" aria-label="我的论文">
    <p class="breadcrumb"><a href="#home">首页</a> / 作者工作台</p><h2>{{ conferenceName || '我的投稿' }}</h2><p v-if="conferenceId"><a :href="`#conference/${conferenceId}`">查看会议门户</a> · <a href="#papers">全部投稿</a></p>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>
    <template v-if="!selected">
      <template v-if="!detail">
      <div class="actions"><button :disabled="busy || disabled" @click="conferenceId ? run('select', conferenceId) : run('choose')">登记新论文</button><button class="secondary" :disabled="busy || disabled" @click="run('list', result.page)">刷新论文</button></div>
      <div v-if="choosing">
        <h4>选择会议</h4><p class="form-hint">仅在会议投稿开始后、摘要截止前可以登记。</p>
        <ul><li v-for="conference in conferences.items" :key="conference.id"><button class="secondary" :disabled="busy || disabled" @click="run('select', conference.id)">{{ conference.name }}</button></li></ul>
        <p v-if="!conferences.total">暂无已发布会议。</p>
        <div class="actions"><button class="secondary" :disabled="busy || disabled || conferences.page <= 1" @click="run('choose', conferences.page - 1)">上一页会议</button><button class="secondary" :disabled="busy || disabled || conferences.page * 10 >= conferences.total" @click="run('choose', conferences.page + 1)">下一页会议</button><button class="secondary" :disabled="busy" @click="choosing = false">取消选择</button></div>
      </div>
      <ul class="papers"><li v-for="paper in result.items" :key="paper.id"><strong>{{ paper.title_zh }}</strong><p>{{ paper.paper_number }} · {{ paperTypes[paper.paper_type] }} · {{ paper.conference_name }}</p><p>{{ paper.author_names }}</p><p class="summary">{{ paper.abstract_zh }}</p><button class="secondary" :disabled="busy || disabled" @click="run('detail', paper.id)">查看详情</button></li></ul>
      <p v-if="!result.total" class="form-hint">你还没有登记论文。</p>
      <div v-if="result.total" class="actions"><span>共 {{ result.total }} 篇 · 第 {{ result.page }} 页</span><button class="secondary" :disabled="busy || disabled || result.page <= 1" @click="run('list', result.page - 1)">上一页</button><button class="secondary" :disabled="busy || disabled || result.page * 10 >= result.total" @click="run('list', result.page + 1)">下一页</button></div>
      </template>
      <p v-if="detail"><button class="text-button" :disabled="busy || disabled" @click="detail = null; closing = ''">← 返回论文列表</button></p>
      <PaperDetail v-if="detail" :paper="detail" />
      <DecisionPanel v-if="detail" :key="detail.id" :paper-id="detail.id" :disabled="busy || disabled" @busy="setBusy" @session-expired="emit('session-expired')" />
      <PaperReviews v-if="detail" :key="detail.id" :paper-id="detail.id" :disabled="busy || disabled" @busy="setBusy" @session-expired="emit('session-expired')" />
      <button v-if="detail?.can_edit" :disabled="busy || disabled" @click="run('edit', detail.id)">修改这篇论文</button>
      <button v-if="detail?.can_delete" class="secondary" :disabled="busy || disabled" @click="run('delete', detail.id)">删除论文</button>
      <button v-if="detail?.can_withdraw" class="secondary" :disabled="busy || disabled" @click="run('withdraw', detail.id)">撤稿</button>
      <form v-if="closing" aria-label="确认删除或撤稿" @submit.prevent="confirmClose">
        <p>{{ closing === 'delete' ? '确认删除这篇论文？删除后不提供恢复，论文编号不会复用。' : '确认撤稿？撤稿后停止参与评审，保留原稿和已有意见，不提供恢复。' }}</p>
        <template v-if="closing === 'withdraw'"><label for="withdrawal-reason">撤稿原因（最多500字）</label><textarea id="withdrawal-reason" v-model="withdrawalReason" required maxlength="500" :disabled="busy || disabled" /></template>
        <button :disabled="busy || disabled || (closing === 'withdraw' && !withdrawalReason.trim())">确认{{ closing === 'delete' ? '删除' : '撤稿' }}</button>
        <button type="button" class="secondary" :disabled="busy" @click="closing = ''">取消</button>
      </form>
    </template>
    <PaperRegistration v-else :key="`${selected.id}-${editingEtag}-${editGeneration}`" :conference="selected" :profile="profile" :paper="editingPaper" :etag="editingEtag" :disabled="disabled" @busy="setBusy" @registered="registered" @cancel="selected = null" @reload="run('edit', editingPaper.id)" @session-expired="emit('session-expired')" />
  </section>
</template>

<style scoped>
.my-papers { margin-top: 28px; border-top: 1px solid #e3e3e3; padding-top: 16px; }
.papers { list-style: none; padding: 0; }
li { padding: 10px 0; overflow-wrap: anywhere; }
.papers > li { border-bottom: 1px solid #e9e9e9; }
.summary { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden; white-space: pre-wrap; }
</style>
