<script setup>
import { formatDateTime } from '../../utils/datetime.js'
import { ref, onMounted } from 'vue'
import { getMyPaper } from '../../api/papers.js'
import { getPaperReviews, getDecision } from '../../api/reviews.js'
import { paperTypes } from './form.js'

// 组件属性与事件
const props = defineProps({
  paper: { type: Object, required: true },
  disabled: Boolean,
  showConference: Boolean,
})

const emit = defineEmits(['open', 'edit', 'session-expired'])

// 异步补充加载的论文详情、评审摘要与录用决定
const detail = ref(null)
const reviews = ref(null)
const decision = ref(null)
const loading = ref(false)
const errors = ref({})

/** 分别读取文件、已开放意见和录用结果；单项失败保留其他栏，未发布决定正常显示。 */
async function load() {
  if (loading.value) return
  loading.value = true
  errors.value = {}

  const results = await Promise.allSettled([
    getMyPaper(props.paper.id),
    getPaperReviews(props.paper.id),
    getDecision(props.paper.id),
  ])

  const keys = ['detail', 'reviews', 'decision']
  results.forEach((result, index) => {
    if (result.status === 'fulfilled') {
      if (index === 0) detail.value = result.value.data
      if (index === 1) reviews.value = result.value
      if (index === 2) decision.value = result.value.data.decision
    } else if (index !== 2 || result.reason.code !== 'DECISION_NOT_FOUND') {
      // 尚未发布决定时后端返回 DECISION_NOT_FOUND，不视为错误
      errors.value[keys[index]] = '加载失败'
      if (result.reason.status === 401) emit('session-expired')
    }
  })

  loading.value = false
}

onMounted(load)
</script>

<template>
  <tr>
    <!-- 论文编号 -->
    <td class="number" data-label="编号">{{ paper.paper_number }}</td>

    <!-- 论文基本信息、文件操作与摘要折叠 -->
    <td class="submission" data-label="论文信息">
      <button class="text-button title" :disabled="disabled" @click="emit('open', 'overview')">
        {{ paper.title_zh }}
      </button>
      <p class="authors">{{ paper.author_names }}</p>
      <p class="metadata">{{ paperTypes[paper.paper_type] }} · {{ formatDateTime(paper.created_at) }}</p>
      <p v-if="showConference" class="metadata">{{ paper.conference_name }}</p>
      <p v-if="paper.withdrawn_at || paper.exited_at" class="state">
        {{ paper.withdrawn_at ? '已撤稿' : '已退出会议' }}
      </p>

      <div class="row-links">
        <template v-if="detail?.body_file">
          <a :href="`/api/files/${detail.body_file.id}/content`" target="_blank" rel="noopener">预览 PDF</a>
          <a :href="`/api/files/${detail.body_file.id}/content?disposition=attachment`" target="_blank" rel="noopener">下载 PDF</a>
        </template>
        <span v-else-if="detail" class="metadata">尚未上传正文</span>
        <button v-if="detail?.can_edit" class="text-button" :disabled="disabled" @click="emit('edit')">
          修改论文
        </button>
      </div>

      <details>
        <summary>展开摘要</summary>
        <p class="abstract">{{ paper.abstract_zh }}</p>
      </details>

      <button
        v-if="Object.keys(errors).length"
        class="text-button retry"
        :disabled="disabled || loading"
        @click="load"
      >
        部分信息加载失败，重试
      </button>
    </td>

    <!-- 评审意见状态 -->
    <td data-label="评审意见">
      <span v-if="errors.reviews">加载失败</span>
      <span v-else-if="!reviews">加载中…</span>
      <template v-else>
        <button class="text-button review-link" :disabled="disabled" @click="emit('open', 'reviews')">
          {{ reviews.received_count }} 份评审意见已开放
        </button>
        <p class="metadata">应收 {{ reviews.expected_count }} 份意见</p>
      </template>
    </td>

    <!-- 录用结果状态 -->
    <td data-label="录用结果">
      <span v-if="errors.decision">加载失败</span>
      <span v-else-if="loading">加载中…</span>
      <button v-else class="text-button decision-link" :disabled="disabled" @click="emit('open', 'decision')">
        {{ decision ? (decision.decision === 'accept' ? '已录用' : '未录用') : '结果尚未发布' }}
      </button>
    </td>
  </tr>
</template>

<style scoped>
td { vertical-align: top; padding: 20px 14px; overflow-wrap: anywhere; line-height: 1.65; }
.number { font-size: 13px; font-weight: 600; }
.title { font-size: 18px; font-weight: 600; text-align: left; line-height: 1.55; }
p { margin: 6px 0; }
.authors { color: #3e6775; }
.metadata { color: #73787b; font-size: 13px; }
.row-links { display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: 14px; margin: 8px 0; }
.review-link, .decision-link { text-align: left; font-weight: 600; }
.decision-link, .state { color: #8c1b13; }
summary { cursor: pointer; color: #3e6775; font-size: 14px; }
.abstract { white-space: pre-wrap; font-size: 14px; }
.retry { font-size: 13px; margin-top: 8px; }
@media (max-width: 700px) {
  tr { display: block; border-bottom: 1px solid #d8dcde; padding: 16px 0; }
  td { display: block; padding: 4px 0; border: 0; }
  td:not(.submission)::before { content: attr(data-label) '：'; color: #73787b; font-size: 13px; }
}
</style>
