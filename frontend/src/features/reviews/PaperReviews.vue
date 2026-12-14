<script setup>
import { formatDateTime } from '../../utils/datetime.js'
import RefreshButton from '../../components/RefreshButton.vue'
import { ref, watch } from 'vue'
import { getPaperReviews } from '../../api/reviews.js'
import DiscussionPanel from './DiscussionPanel.vue'

// 组件属性与事件
const props = defineProps({
  paperId: { type: String, required: true },
  conferenceId: { type: String, default: '' },
  disabled: Boolean,
  showPaperNumber: { type: Boolean, default: true },
})
const emit = defineEmits(['busy', 'session-expired'])

// 评审意见列表与当前展开的讨论状态
const result = ref(null)
const selected = ref(null) // 当前展开讨论的任务 ID
const discussionPanel = ref(null)
const error = ref('')
const busy = ref(false)
let started = false

// 同一个按钮展开或收起讨论，收起前检查未发表的回复。
function toggleDiscussion(taskId) {
  if (selected.value === taskId) {
    discussionPanel.value?.close()
  } else {
    selected.value = taskId
  }
}

// 按作者或会议管理员入口读取意见，失败保留当前列表。
async function load() {
  if (busy.value || props.disabled) return

  busy.value = true
  emit('busy', true)
  error.value = ''

  try {
    result.value = await getPaperReviews(props.paperId, props.conferenceId)
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '读取意见失败'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 组件可用后自动加载一次评审意见
watch(() => props.disabled, disabled => {
  if (!disabled && !started) {
    started = true
    load()
  }
}, { immediate: true })
</script>

<template>
  <section aria-label="论文评审意见">
    <!-- 标题与错误提示 -->
    <div class="refresh-heading">
      <h4>论文评审意见</h4>
      <RefreshButton label="刷新意见" :busy="busy" :disabled="busy || disabled" @click="load" />
    </div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>

    <!-- 评审意见汇总与审稿人列表 -->
    <template v-if="result">
      <p>
        <template v-if="showPaperNumber">{{ result.paper_number }} · </template>{{ conferenceId ? '已提交' : '已开放' }}
        {{ result.received_count }} / 应收 {{ result.expected_count }} 份意见
      </p>
      <p>
        回复开始：{{ formatDateTime(result.starts_at) }}
        · 截止：{{ formatDateTime(result.due_at) }}
      </p>
      <p v-if="!result.items.length">暂无可查看的初审意见。</p>

      <ul>
        <li v-for="review in result.items" :key="review.task_id">
          审稿人 {{ review.anonymous_code }} · {{ review.published_at ? '已发布' : '尚未发布' }}
          <button
            type="button"
            class="discussion-toggle"
            :aria-expanded="selected === review.task_id"
            :disabled="busy || disabled || (!!selected && selected !== review.task_id)"
            @click="toggleDiscussion(review.task_id)"
          >
            <span class="triangle" :class="{ expanded: selected === review.task_id }" aria-hidden="true"></span>
            {{ selected === review.task_id ? '收起' : '展开' }}
          </button>
        </li>
      </ul>
    </template>

    <!-- 展开的初审意见与讨论面板 -->
    <DiscussionPanel
      v-if="selected"
      ref="discussionPanel"
      :key="selected"
      :task-id="selected"
      :disabled="busy || disabled"
      @busy="emit('busy', $event)"
      @session-expired="emit('session-expired')"
      @close="selected = null"
    />
  </section>
</template>

<style scoped>
.discussion-toggle { display: inline-flex; align-items: center; gap: 5px; margin-left: 8px; padding: 2px 0; border: 0; border-radius: 0; background: transparent; color: var(--link); font-size: .875rem; vertical-align: baseline; }
.discussion-toggle:hover { background: transparent; color: var(--accent); }
.triangle { width: 0; height: 0; border-top: 4px solid transparent; border-bottom: 4px solid transparent; border-left: 5px solid currentColor; }
.triangle.expanded { transform: rotate(90deg); }
</style>
