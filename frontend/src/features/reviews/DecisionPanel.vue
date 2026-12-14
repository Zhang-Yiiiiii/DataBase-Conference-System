<script setup>
import { formatDateTime } from '../../utils/datetime.js'
import RefreshButton from '../../components/RefreshButton.vue'
import { confirmAction } from '../../components/confirmation.js'
import { ref, watch } from 'vue'
import { getDecision, confirmDecision, exitAcceptedPaper } from '../../api/reviews.js'
import { recommendations } from './initialForm.js'
import FinalPanel from '../papers/FinalPanel.vue'

// 组件属性与事件
const props = defineProps({
  paperId: { type: String, required: true },
  conferenceId: { type: String, default: '' },
  disabled: Boolean,
})
const emit = defineEmits(['busy', 'session-expired'])

// 录用决定数据与表单状态
const state = ref(null)
const etag = ref('')
const form = ref({
  decision: '',
  reason: '',
  acknowledge_missing: false, // 管理员确认时显式知晓缺失复评
})
const exitReason = ref('')
const busy = ref(false)
const error = ref('')
const notice = ref('')
let started = false // 防止首次加载重复触发

// 管理员确认需要显式知晓缺失复评；作者只读取已发布结果。
// action 为 read、confirm 或 exit，分别表示读取、确认决定和办理退出。
async function run(action = 'read') {
  if (busy.value || props.disabled) return
  if (action === 'confirm' && !await confirmAction(`确认${form.value.decision === 'accept' ? '录用' : '不录用'}这篇论文？`)) return
  if (action === 'exit' && !await confirmAction('确认记录录用后退出？原录用结果仍会保留。')) return

  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''

  try {
    const result = action === 'confirm'
      ? await confirmDecision(props.conferenceId, props.paperId, form.value, etag.value)
      : action === 'exit'
        ? await exitAcceptedPaper(props.conferenceId, props.paperId, exitReason.value, etag.value)
        : await getDecision(props.paperId, props.conferenceId)

    state.value = result.data
    etag.value = result.etag
    form.value = {
      decision: result.data.decision?.decision || '',
      reason: result.data.decision?.reason || '',
      acknowledge_missing: false,
    }

    if (action !== 'read') {
      notice.value = action === 'exit'
        ? '已记录退出。'
        : result.data.decision?.published_at
          ? '决定已确认，结果已向作者发布。'
          : '决定已确认，到发布时间后向作者开放。'
    }
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    if (!props.conferenceId && failure.code === 'DECISION_NOT_FOUND') {
      state.value = null
      notice.value = '录用结果尚未发布。'
    } else {
      error.value = failure.message || '请求失败，请刷新核对。'
    }
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 刷新决定状态；管理员端刷新前提示未保存改动将被覆盖
async function reload() {
  if (props.conferenceId && !await confirmAction('刷新会覆盖未保存的决定内容，是否继续？')) return
  run()
}

// 组件可用后自动加载一次录用决定
watch(() => props.disabled, disabled => {
  if (!disabled && !started) {
    started = true
    run()
  }
}, { immediate: true })
</script>

<template>
  <section class="decision" aria-label="录用决定">
    <!-- 标题与状态提示 -->
    <div class="refresh-heading">
      <h4>录用决定</h4>
      <RefreshButton label="刷新结果" :busy="busy" :disabled="busy || disabled" @click="reload" />
    </div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <template v-if="state">
      <!-- 当前录用结果与时间节点 -->
      <p v-if="state.decision">
        <strong>{{ state.decision.decision === 'accept' ? '录用' : '未录用' }}</strong>
        · {{ state.decision.published_at ? '已发布' : '已确认，尚未发布' }}
      </p>
      <p v-if="state.decision" class="body">{{ state.decision.reason }}</p>
      <p v-if="state.exited_at">已退出：{{ state.exit_reason }}</p>
      <p>定稿截止：{{ formatDateTime(state.final_due_at) }}</p>

      <!-- 管理员视图：复评汇总、人工决定与录用后退出 -->
      <template v-if="conferenceId">
        <p>复评完成 {{ state.completed_count }} / 应收 {{ state.expected_count }}，缺失 {{ state.missing_count }} 份。</p>
        <p>
          复评截止：{{ formatDateTime(state.reassessment_due_at) }}
          · 结果发布：{{ formatDateTime(state.decision_publish_at) }}
        </p>

        <ul>
          <li v-for="review in state.reviews" :key="review.task_id">
            <strong>{{ review.anonymous_code }}</strong> · {{ review.initial_submitted ? '初审已交' : '初审缺失' }}
            <template v-if="review.reassessment">
              <p>{{ recommendations.find(([value]) => value === review.reassessment.recommendation)?.[1] }}</p>
              <p class="body">{{ review.reassessment.reason }}</p>
            </template>
            <p v-else>复评缺失</p>
          </li>
        </ul>

        <p v-if="state.lock_reason">{{ state.lock_reason }}</p>

        <!-- 人工决定表单 -->
        <form @submit.prevent="run('confirm')">
          <fieldset :disabled="busy || disabled || !state.can_confirm">
            <legend>人工决定</legend>
            <label>
              结果
              <select v-model="form.decision" required>
                <option disabled value="">请选择</option>
                <option value="accept">录用</option>
                <option value="reject">未录用</option>
              </select>
            </label>
            <label>
              决定理由
              <textarea v-model="form.reason" required maxlength="10000" rows="4" />
            </label>
            <label v-if="state.missing_count" class="check">
              <input v-model="form.acknowledge_missing" type="checkbox" required />
              我已知晓仍有 {{ state.missing_count }} 份复评缺失，并根据已有材料作出决定。
            </label>
            <button>确认决定</button>
          </fieldset>
        </form>

        <!-- 录用后退出表单 -->
        <form v-if="state.can_exit" @submit.prevent="run('exit')">
          <label>
            录用后退出原因
            <textarea v-model="exitReason" required maxlength="500" rows="3" :disabled="busy || disabled" />
          </label>
          <button class="secondary" :disabled="busy || disabled || !exitReason.trim()">记录录用后退出</button>
        </form>
      </template>

      <!-- 已发布录用且未退出时展示定稿面板 -->
      <FinalPanel
        v-if="state.decision?.decision === 'accept' && state.decision.published_at && !state.exited_at"
        :key="`${paperId}-${state.decision.published_at}`"
        :paper-id="paperId"
        :conference-id="conferenceId"
        :disabled="busy || disabled"
        @busy="emit('busy', $event)"
        @session-expired="emit('session-expired')"
      />
    </template>
  </section>
</template>

<style scoped>
.decision { border:1px solid #e3e3e3; padding:16px; margin:16px 0; border-radius: 3px; }
fieldset { min-width:0; border:1px solid #e3e3e3; padding:12px; }
label { display:block; margin:12px 0; }
select,textarea { display:block; width:100%; box-sizing:border-box; padding:8px; font:inherit; }
.body { white-space:pre-wrap; overflow-wrap:anywhere; }
.check { display:flex; align-items:center; gap:8px; }.check input { width:auto; }
</style>
