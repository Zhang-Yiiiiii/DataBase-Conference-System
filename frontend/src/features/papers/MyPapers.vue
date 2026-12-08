<script setup>
import { computed, ref, watch } from 'vue'
import RefreshButton from '../../components/RefreshButton.vue'
import { listMyPapers, getMyPaper, deletePaper, withdrawPaper } from '../../api/papers.js'
import { listPublicConferences, getPublicConference } from '../../api/portal.js'
import { conferencePage } from '../../api/catalog.js'
import PaperRegistration from './PaperRegistration.vue'
import PaperDetail from './PaperDetail.vue'
import PaperHeading from './PaperHeading.vue'
import PaperReviews from '../reviews/PaperReviews.vue'
import DecisionPanel from '../reviews/DecisionPanel.vue'
import PaperListRow from './PaperListRow.vue'
import { formatPaperDate } from './form.js'

// 组件属性与事件
const props = defineProps({
  conferenceId: { type: String, default: '' }, // 指定会议时仅展示该会议下的投稿
  profile: { type: Object, required: true },
  disabled: Boolean,
})

const emit = defineEmits(['busy', 'session-expired'])

// 列表与会议选择状态
const result = ref({ items: [], total: 0, page: 1 })
const conferences = ref({ items: [], total: 0, page: 1 })
const choosing = ref(false)
const conferenceInfo = ref(null)
const listGeneration = ref(0) // 用于强制刷新列表行组件

// 登记、编辑与详情视图状态
const selected = ref(null)
const editingPaper = ref(null)
const editingEtag = ref('')
const editGeneration = ref(0)
const detail = ref(null)
const detailTab = ref('overview')

// 删除、撤稿确认与请求反馈状态
const closing = ref('') // 'delete' 或 'withdraw'
const closingEtag = ref('')
const withdrawalReason = ref('')
const busy = ref(false)
const error = ref('')
const notice = ref('')
let started = false

// 按是否限定会议选择对应的分页接口
const loadPapers = (page = 1) =>
  props.conferenceId ? conferencePage('/me/papers', props.conferenceId, page) : listMyPapers(page)

const conferenceName = computed(() =>
  props.conferenceId ? (conferenceInfo.value?.name || result.value.items[0]?.conference_name || '') : '',
)

// 统一报告请求忙碌状态，避免父页面在登记期间退出登录或提交其他表单
function setBusy(value) {
  busy.value = value
  emit('busy', value)
}

/** action为列表、会议选择或详情查询；失败保留已有表单，登录失效通知父组件。 */
async function run(action, value = 1) {
  if (busy.value || props.disabled) return
  setBusy(true)
  error.value = ''

  try {
    closing.value = ''

    if (action === 'list') {
      result.value = await loadPapers(value)
      listGeneration.value++
      if (props.conferenceId && !conferenceInfo.value) {
        conferenceInfo.value = await getPublicConference(props.conferenceId)
      }
    }

    if (action === 'choose') {
      conferences.value = await listPublicConferences(value)
      choosing.value = true
    }

    if (action === 'select') {
      const conference = await getPublicConference(value)
      const now = Date.now()
      if (
        !conference.submission_opens_at ||
        !conference.abstract_due_at ||
        now < Date.parse(conference.submission_opens_at) ||
        now >= Date.parse(conference.abstract_due_at)
      ) {
        throw new Error('该会议当前不在新论文登记时间内。')
      }
      selected.value = conference
      editingPaper.value = null
      editingEtag.value = ''
      choosing.value = false
      detail.value = null
      notice.value = ''
    }

    if (action === 'detail') {
      detail.value = null
      detail.value = (await getMyPaper(value)).data
    }

    if (action === 'delete' || action === 'withdraw') {
      const latest = await getMyPaper(value)
      detail.value = latest.data
      closingEtag.value = latest.etag
      if (!(action === 'delete' ? latest.data.can_delete : latest.data.can_withdraw)) {
        throw new Error('当前阶段不允许该操作，请查看最新详情。')
      }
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
  } finally {
    setBusy(false)
  }
}

// 列表中的论文标题、评审和结果链接进入对应栏目。
async function openPaper(paperId, tab = 'overview') {
  if (busy.value || props.disabled) return
  notice.value = ''
  detailTab.value = tab
  await run('detail', paperId)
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
      notice.value = '论文已删除。'
    } else {
      detail.value = (await withdrawPaper(detail.value.id, withdrawalReason.value, closingEtag.value)).data
      notice.value = '论文已撤稿。'
    }
    closing.value = ''

    try {
      result.value = await loadPapers(1)
    } catch {
      error.value = '操作已完成，列表刷新失败，请点击刷新论文。'
    }
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '操作失败，请重试。'
  } finally {
    setBusy(false)
  }
}

/** 登记成功立即显示返回详情，再刷新列表；列表刷新失败不会让用户重复登记。 */
async function registered(paper) {
  selected.value = null
  detail.value = paper
  detailTab.value = 'overview'
  notice.value = editingPaper.value ? '修改已保存' : '登记成功'
  editingPaper.value = null

  try {
    result.value = await loadPapers(1)
  } catch {
    error.value = '论文已登记，列表刷新失败，请点击刷新论文。'
  }
}

// 等父组件完成登录和资料加载后再取列表，避免首次挂载时被disabled跳过
watch(
  () => props.disabled,
  disabled => {
    if (!disabled && !started) {
      started = true
      run('list')
    }
  },
  { immediate: true },
)
</script>

<template>
  <section class="my-papers" aria-label="我的论文">
    <!-- 面包屑导航与页面标题 -->
    <p class="breadcrumb">
      <a href="#home">← 返回首页</a>
      <template v-if="conferenceId">
        · <a :href="`#conference/${conferenceId}`">会议门户</a>
        · <a href="#papers">全部投稿</a>
      </template>
    </p>
    <h2 v-if="!detail || selected" class="conference-heading">{{ conferenceName || '我的投稿' }}</h2>
    <p v-if="conferenceInfo && !detail && !selected" class="deadline">
      摘要截止：{{ formatPaperDate(conferenceInfo.abstract_due_at) }} · 正文截止：{{ formatPaperDate(conferenceInfo.paper_due_at) }}（北京时间）
    </p>

    <!-- 错误与操作提示 -->
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <!-- 列表与详情视图 -->
    <template v-if="!selected">
      <!-- 我的投稿列表 -->
      <template v-if="!detail">
        <div class="list-toolbar">
          <span class="list-label">
            我的投稿
            <RefreshButton label="刷新论文" :busy="busy" :disabled="busy || disabled" @click="run('list', result.page)" />
          </span>
          <div class="list-buttons">
            <button :disabled="busy || disabled" @click="conferenceId ? run('select', conferenceId) : run('choose')">
              登记新论文
            </button>
          </div>
        </div>

        <!-- 跨会议登记时的会议选择面板 -->
        <div v-if="choosing">
          <h4>选择会议</h4>
          <p class="form-hint">仅在会议投稿开始后、摘要截止前可以登记。</p>
          <ul>
            <li v-for="conference in conferences.items" :key="conference.id">
              <button class="secondary" :disabled="busy || disabled" @click="run('select', conference.id)">
                {{ conference.name }}
              </button>
            </li>
          </ul>
          <p v-if="!conferences.total">暂无已发布会议。</p>
          <div class="actions">
            <button class="secondary" :disabled="busy || disabled || conferences.page <= 1" @click="run('choose', conferences.page - 1)">
              上一页会议
            </button>
            <button class="secondary" :disabled="busy || disabled || conferences.page * 10 >= conferences.total" @click="run('choose', conferences.page + 1)">
              下一页会议
            </button>
            <button class="secondary" :disabled="busy" @click="choosing = false">取消选择</button>
          </div>
        </div>

        <!-- 投稿表格 -->
        <table v-if="result.total" class="papers" aria-label="投稿列表">
          <colgroup>
            <col class="number-column">
            <col class="paper-column">
            <col class="review-column">
            <col class="decision-column">
          </colgroup>
          <thead>
            <tr>
              <th scope="col">编号</th>
              <th scope="col">论文信息</th>
              <th scope="col">评审意见</th>
              <th scope="col">录用结果</th>
            </tr>
          </thead>
          <tbody>
            <PaperListRow
              v-for="paper in result.items"
              :key="`${paper.id}-${listGeneration}`"
              :paper="paper"
              :show-conference="!conferenceId"
              :disabled="busy || disabled"
              @open="openPaper(paper.id, $event)"
              @edit="run('edit', paper.id)"
              @session-expired="emit('session-expired')"
            />
          </tbody>
        </table>

        <p v-if="!result.total" class="form-hint">你还没有登记论文。</p>

        <!-- 列表分页 -->
        <div v-if="result.total" class="actions">
          <span>共 {{ result.total }} 篇 · 第 {{ result.page }} 页</span>
          <button class="secondary" :disabled="busy || disabled || result.page <= 1" @click="run('list', result.page - 1)">
            上一页
          </button>
          <button class="secondary" :disabled="busy || disabled || result.page * 10 >= result.total" @click="run('list', result.page + 1)">
            下一页
          </button>
        </div>
      </template>

      <!-- 论文详情与分栏 -->
      <p v-if="detail">
        <button class="text-button" :disabled="busy || disabled" @click="detail = null; closing = ''">
          ← 返回论文列表
        </button>
      </p>

      <template v-if="detail">
        <PaperHeading :paper="detail" />
        <nav class="module-tabs detail-tabs" aria-label="论文栏目">
          <button
            v-for="[value, label] in [['overview', '论文详情'], ['reviews', '评审与讨论'], ['decision', '录用与定稿']]"
            :key="value"
            :class="{ active: detailTab === value }"
            :aria-current="detailTab === value ? 'page' : undefined"
            :disabled="busy || disabled"
            @click="detailTab = value; closing = ''"
          >
            {{ label }}
          </button>
        </nav>
      </template>

      <!-- 切换栏目只隐藏组件，保留讨论输入和定稿表单；返回列表时再卸载。 -->
      <PaperDetail
        v-if="detail"
        v-show="detailTab === 'overview'"
        :key="detail.id"
        :paper="detail"
        :show-heading="false"
      />
      <DecisionPanel
        v-if="detail"
        v-show="detailTab === 'decision'"
        :key="detail.id"
        :paper-id="detail.id"
        :disabled="busy || disabled"
        @busy="setBusy"
        @session-expired="emit('session-expired')"
      />
      <PaperReviews
        v-if="detail"
        v-show="detailTab === 'reviews'"
        :key="detail.id"
        :paper-id="detail.id"
        :disabled="busy || disabled"
        @busy="setBusy"
        @session-expired="emit('session-expired')"
      />

      <!-- 详情页编辑、删除与撤稿操作 -->
      <div v-if="detail && detailTab === 'overview'" class="actions paper-actions">
        <button v-if="detail?.can_edit" :disabled="busy || disabled" @click="run('edit', detail.id)">
          修改这篇论文
        </button>
        <button v-if="detail?.can_delete" class="secondary" :disabled="busy || disabled" @click="run('delete', detail.id)">
          删除论文
        </button>
        <button v-if="detail?.can_withdraw" class="secondary" :disabled="busy || disabled" @click="run('withdraw', detail.id)">
          撤稿
        </button>
      </div>

      <!-- 删除或撤稿二次确认表单 -->
      <form v-if="closing" aria-label="确认删除或撤稿" @submit.prevent="confirmClose">
        <p>
          {{ closing === 'delete' ? '确认删除这篇论文？删除后无法恢复。' : '确认撤稿？撤稿后停止参与评审，且无法恢复。' }}
        </p>
        <template v-if="closing === 'withdraw'">
          <label for="withdrawal-reason">撤稿原因（最多500字）</label>
          <textarea
            id="withdrawal-reason"
            v-model="withdrawalReason"
            required
            maxlength="500"
            :disabled="busy || disabled"
          />
        </template>
        <button :disabled="busy || disabled || (closing === 'withdraw' && !withdrawalReason.trim())">
          确认{{ closing === 'delete' ? '删除' : '撤稿' }}
        </button>
        <button type="button" class="secondary" :disabled="busy" @click="closing = ''">取消</button>
      </form>
    </template>

    <!-- 论文登记与修改表单 -->
    <PaperRegistration
      v-else
      :key="`${selected.id}-${editingEtag}-${editGeneration}`"
      :conference="selected"
      :profile="profile"
      :paper="editingPaper"
      :etag="editingEtag"
      :disabled="disabled"
      @busy="setBusy"
      @registered="registered"
      @cancel="selected = null"
      @reload="run('edit', editingPaper.id)"
      @session-expired="emit('session-expired')"
    />
  </section>
</template>

<style scoped>
.my-papers { min-width: 0; }
.conference-heading { font-size: 30px; color: #2c3a4a; overflow-wrap: anywhere; margin-bottom: 12px; }
.list-toolbar { display: flex; justify-content: space-between; align-items: end; gap: 16px; margin-top: 28px; border-bottom: 1px solid #d8dcde; }
.list-label { padding: 12px 18px; border: 1px solid #d8dcde; border-bottom: 0; font-weight: 600; white-space: nowrap; }
.list-buttons { display: flex; gap: 10px; padding-bottom: 8px; }
.list-buttons button { padding: 7px 12px; font-size: 14px; }
.papers { width: 100%; table-layout: fixed; }
.papers th { background: transparent; color: #2c3a4a; font-size: 14px; padding: 13px 14px; border-bottom: 2px solid #d8dcde; }
.number-column { width: 16%; }.paper-column { width: 46%; }.review-column { width: 23%; }.decision-column { width: 15%; }
.detail-tabs { margin: 12px 0 24px; }
.paper-actions { border-top: 1px solid #e3e3e3; padding-top: 18px; }
@media(max-width:700px) {
  .papers, .papers tbody { display: block; }
  .papers colgroup, .papers thead { display: none; }
  .conference-heading { font-size: 24px; }
  .list-toolbar { align-items: center; gap: 8px; }
  .list-label { padding: 10px; }.list-buttons { flex-wrap: wrap; justify-content: flex-end; }
}
</style>
