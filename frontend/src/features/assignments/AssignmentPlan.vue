<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { computed, onMounted, ref } from 'vue'
import { getAssignmentPlan, generateAssignmentPlan, addAssignmentTask, removeAssignmentTask, publishAssignmentPlan } from '../../api/assignments.js'
import PaperReviews from '../reviews/PaperReviews.vue'
import DecisionPanel from '../reviews/DecisionPanel.vue'
import PaperDeadlineEditor from '../reviews/PaperDeadlineEditor.vue'

// 组件属性与事件
const props = defineProps({ conferenceId: { type: String, required: true } })
const emit = defineEmits(['busy', 'session-expired', 'close'])

// 分配方案与版本状态
const plan = ref(null)
const etag = ref('') // 乐观锁版本标记，用于检测并发修改
const stale = ref(false) // 发生冲突或结果不确定时需先刷新

// 论文评审意见子面板状态
const reviewPaper = ref('')
const readingReviews = ref(false)
const reviewRefresh = ref(0) // 截止时间更新后递增以刷新评审与决定面板

// 请求与交互提示状态
const busy = ref(false)
const error = ref('')
const notice = ref('')
const confirming = ref('') // 当前待确认操作：generate / publish / remove
const removing = ref(null) // 待移除的未发布任务
const manual = ref({ paper_id: '', reviewer_id: '', assignment_note: '' })

// 派生统计数据
const pending = computed(() => plan.value?.tasks.filter(task => !task.published_at && !task.historical).length || 0)
const reviewerById = computed(() => new Map(plan.value?.reviewers.map(reviewer => [reviewer.id, reviewer])))
const missing = computed(() => plan.value?.shortages.reduce((total, item) => total + item.missing, 0) || 0)

// 同步评审意见子面板的忙碌状态
function reviewsBusy(value) {
  readingReviews.value = value
  emit('busy', value)
}

/** 生成和刷新共用状态，失败保留旧方案；版本冲突后必须主动刷新。 */
async function run(action = 'load') {
  if (busy.value || readingReviews.value) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''

  try {
    let result
    if (action === 'generate') result = await generateAssignmentPlan(props.conferenceId, etag.value)
    else if (action === 'add') result = await addAssignmentTask(props.conferenceId, manual.value, etag.value)
    else if (action === 'remove') result = await removeAssignmentTask(props.conferenceId, removing.value.id, etag.value)
    else if (action === 'publish') result = await publishAssignmentPlan(props.conferenceId, etag.value)
    else result = await getAssignmentPlan(props.conferenceId)

    plan.value = result.data
    etag.value = result.etag
    stale.value = false
    confirming.value = ''
    removing.value = null
    if (action === 'add') manual.value = { paper_id: '', reviewer_id: '', assignment_note: '' }

    notice.value = {
      generate: '待确认方案已保存。',
      add: '人工任务已保存，等待发布。',
      remove: '未发布任务已移除。',
      publish: '任务已发布，到会议审稿开始时间后开放。',
    }[action] || ''
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    if (action !== 'load') {
      if (failure.code === 'ASSIGNMENT_CONFLICT' || !failure.status) stale.value = true
      confirming.value = ''
    }
    error.value = failure.message || '请求结果暂未确认，请刷新查看已保存方案。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

onMounted(() => run())
</script>

<template>
  <section class="assignment-plan" aria-label="评审分配方案" :aria-busy="busy">
    <!-- 标题栏与反馈提示 -->
    <div class="refresh-heading">
      <h3>评审分配方案</h3>
      <RefreshButton label="刷新方案" :busy="busy" :disabled="busy" @click="run()" />
    </div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>
    <div class="actions">
      <button class="secondary" :disabled="busy" @click="emit('close')">关闭</button>
    </div>

    <template v-if="plan">
      <!-- 方案摘要与批量操作 -->
      <p>符合送审条件 {{ plan.eligible_paper_count }} 篇 · 每篇需要 {{ plan.target_review_count }} 位审稿人 · 缺额合计 {{ missing }} 人次</p>
      <p v-if="!plan.can_generate" class="form-hint">正文截止后可以生成方案，请届时刷新。</p>
      <p v-else-if="!plan.eligible_paper_count" class="form-hint">当前没有符合送审条件的论文。</p>
      <button :disabled="busy || stale || !plan.can_generate" @click="confirming = 'generate'">
        {{ plan.plan_exists ? '重新生成待确认方案' : '生成待确认方案' }}
      </button>
      <button :disabled="busy || stale || !plan.can_generate || !pending" @click="confirming = 'publish'">
        发布 {{ pending }} 项待确认任务
      </button>

      <!-- 操作二次确认区 -->
      <div v-if="confirming">
        <p v-if="confirming === 'generate'">重新生成将覆盖未发布的分配，包括人工调整。已发布任务不变。确认继续？</p>
        <template v-else-if="confirming === 'publish'">
          <p>确认发布全部有效草案？发布后不能移除或替换审稿人。</p>
          <p v-if="missing">当前仍缺 {{ missing }} 人次，可以先发布已有任务，再补齐缺额。</p>
        </template>
        <p v-else>确认移除 {{ removing.paper_title }} 分配给 {{ removing.reviewer_email }} 的未发布任务？</p>
        <button :disabled="busy || stale" @click="run(confirming)">
          确认{{ confirming === 'publish' ? '发布' : confirming === 'remove' ? '移除' : '生成并保存' }}
        </button>
        <button class="secondary" :disabled="busy" @click="confirming = ''">取消</button>
      </div>

      <!-- 人工添加任务表单 -->
      <form @submit.prevent="run('add')">
        <fieldset :disabled="busy || stale || !plan.can_generate">
          <legend>人工添加任务</legend>
          <label for="assignment-paper">论文</label>
          <select id="assignment-paper" v-model="manual.paper_id" required>
            <option disabled value="">请选择论文</option>
            <option v-for="paper in plan.papers" :key="paper.id" :value="paper.id">
              {{ paper.title }} · {{ paper.paper_number }}
            </option>
          </select>

          <label for="assignment-reviewer">审稿人</label>
          <select id="assignment-reviewer" v-model="manual.reviewer_id" required>
            <option disabled value="">请选择审稿人</option>
            <option v-for="reviewer in plan.reviewers" :key="reviewer.id" :value="reviewer.id">
              {{ reviewer.email }} · 已占用{{ reviewer.assigned_count }}/{{ reviewer.capacity }} · {{ reviewer.keywords.join('、') || '未填领域' }}
            </option>
          </select>

          <label for="assignment-note">选择原因（必填，最多500字）</label>
          <textarea id="assignment-note" v-model="manual.assignment_note" required maxlength="500" />

          <details class="inline-help">
            <summary>人工分配规则</summary>
            <p>可选择关键词不匹配的审稿人，但须满足回避要求、审稿容量和每篇人数限制。</p>
          </details>
          <button :disabled="!manual.assignment_note.trim()">保存人工任务</button>
        </fieldset>
      </form>

      <!-- 已保存任务与单篇评审面板 -->
      <h4>已保存任务</h4>
      <label>
        查看论文评审意见
        <select v-model="reviewPaper" :disabled="busy || readingReviews">
          <option value="">请选择论文</option>
          <option v-for="paper in plan.papers" :key="paper.id" :value="paper.id">
            {{ paper.paper_number }} · {{ paper.title }}
          </option>
        </select>
      </label>

      <PaperDeadlineEditor
        v-if="reviewPaper"
        :key="reviewPaper"
        :paper-id="reviewPaper"
        :conference-id="conferenceId"
        :disabled="busy || readingReviews"
        @busy="reviewsBusy"
        @session-expired="emit('session-expired')"
        @updated="reviewRefresh++"
      />
      <PaperReviews
        v-if="reviewPaper"
        :show-paper-number="false"
        :key="`${reviewPaper}-${reviewRefresh}`"
        :paper-id="reviewPaper"
        :conference-id="conferenceId"
        :disabled="busy || readingReviews"
        @busy="reviewsBusy"
        @session-expired="emit('session-expired')"
      />
      <DecisionPanel
        v-if="reviewPaper"
        :key="`${reviewPaper}-${reviewRefresh}`"
        :paper-id="reviewPaper"
        :conference-id="conferenceId"
        :disabled="busy || readingReviews"
        @busy="reviewsBusy"
        @session-expired="emit('session-expired')"
      />

      <!-- 分配任务明细表 -->
      <p v-if="!plan.tasks.length">暂无已保存任务。</p>
      <div v-else class="table-scroll">
        <table>
          <thead>
            <tr>
              <th>论文</th>
              <th>审稿人</th>
              <th>匿名代号</th>
              <th>来源</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="task in plan.tasks" :key="task.id">
              <td>
                {{ task.paper_title }}
                <small>{{ task.paper_number }}</small>
              </td>
              <td>
                {{ task.reviewer_name || '未填写姓名' }}
                <small>{{ task.reviewer_email }}</small>
              </td>
              <td>{{ task.anonymous_code }}</td>
              <td>
                {{ task.assignment_source === 'auto' ? '自动分配' : '人工选择' }}
                <small v-if="task.assignment_note">{{ task.assignment_note }}</small>
                <details v-if="!task.historical" class="match">
                  <summary>匹配依据</summary>
                  <dl>
                    <dt>共同英文关键词</dt>
                    <dd>{{ task.shared_keywords.join('、') || '无' }}</dd>
                    <dt>本会议任务 / 容量</dt>
                    <dd>{{ reviewerById.get(task.reviewer_id).assigned_count }} / {{ reviewerById.get(task.reviewer_id).capacity }}</dd>
                    <dt>当前资格与回避检查</dt>
                    <dd>{{ task.eligible_pair ? '通过' : '未通过' }}</dd>
                  </dl>
                </details>
              </td>
              <td>
                {{ task.historical ? '历史记录（不占容量）' : task.published_at ? '已发布（固定）' : '待确认' }}
                <button
                  v-if="!task.published_at && !task.historical"
                  class="secondary"
                  :disabled="busy || stale"
                  @click="removing = task; confirming = 'remove'"
                >
                  移除
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 论文缺额说明 -->
      <h4>论文缺额</h4>
      <p v-if="!plan.shortages.length">
        {{ plan.eligible_paper_count ? '当前符合送审条件的论文均无缺额。' : '当前无待分配论文。' }}
      </p>
      <ul>
        <li v-for="item in plan.shortages" :key="item.paper_id">
          <strong>{{ item.paper_title }}</strong> · {{ item.paper_number }}
          <p>缺少 {{ item.missing }} 位 · 自动匹配候选 {{ item.candidate_count }} 位 · {{ item.reason }}</p>
        </li>
      </ul>
    </template>
  </section>
</template>

<style scoped>
.assignment-plan { margin-top: 24px; overflow-wrap: anywhere; }
.table-scroll { overflow-x: auto; margin-top: 12px; }
table { width: 100%; border-collapse: collapse; }
td, th { padding: 10px; border: 1px solid #e3e3e3; text-align: left; min-width: 80px; }
small { display: block; color: #73787b; margin-top: 6px; }
.match summary { color: #3e6775; cursor: pointer; margin-top: 5px; }
.match dl { margin: 8px 0; min-width: 10em; font-size: 14px; }
.match dt { color: #626970; }
.match dd { margin: 0 0 6px; }
fieldset { min-width: 0; border: 1px solid #e3e3e3; padding: 16px; margin: 18px 0; border-radius: 3px; }
</style>
