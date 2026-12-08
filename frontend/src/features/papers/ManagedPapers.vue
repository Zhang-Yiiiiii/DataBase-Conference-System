<script setup>
import { onMounted, ref } from 'vue'
import { request } from '../../api/client.js'
import { formatPaperDate, paperTypes } from './form.js'
import PaperDetail from './PaperDetail.vue'
import PaperReviews from '../reviews/PaperReviews.vue'
import DecisionPanel from '../reviews/DecisionPanel.vue'

// 组件属性与事件
const props = defineProps({
  conferenceId: { type: String, required: true },
})

const emit = defineEmits(['busy', 'session-expired'])

// 论文状态文案映射与接口前缀
const statuses = {
  registered: '已登记',
  ineligible: '不具备送审资格',
  awaiting_assignment: '待分配 / 待审稿开放',
  under_review: '送审中',
  reviews_returned: '评审意见已返回',
  decision_pending: '决定已确认，待发布',
  accepted: '已录用',
  rejected: '未录用',
  final_submitted: '已提交定稿',
  withdrawn: '已撤稿',
  exited: '录用后退出',
}

const base = `/manage/conferences/${props.conferenceId}/papers`

// 筛选条件与列表状态
const keyword = ref('')
const status = ref('')
const page = ref(1)
const result = ref(null)

// 详情视图与请求状态
const detail = ref(null)
const tab = ref('detail')
const busy = ref(false)
const childBusy = ref(false)
const error = ref('')

// 同步子面板忙碌状态给父组件
function setChildBusy(value) {
  childBusy.value = value
  emit('busy', value)
}

// 统一处理请求错误与登录失效
function showError(failure) {
  error.value = failure.message || '读取论文失败'
  if (failure.status === 401) emit('session-expired')
}

/** 搜索和翻页共用查询，页码从1开始；只有请求成功才替换列表。 */
async function load(target = 1) {
  busy.value = true
  emit('busy', true)
  error.value = ''

  try {
    const params = new URLSearchParams({
      keyword: keyword.value,
      page: String(target),
      page_size: '10',
    })
    if (status.value) params.set('status', status.value)
    result.value = await request(`${base}?${params}`)
    page.value = target
  } catch (failure) {
    showError(failure)
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

/** 先取得管理员可见的原稿，再按选中的标签加载评审或录用信息。 */
async function open(paper, selected = 'detail') {
  busy.value = true
  emit('busy', true)
  error.value = ''

  try {
    detail.value = await request(`${base}/${paper.id}`)
    tab.value = selected
  } catch (failure) {
    showError(failure)
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

onMounted(() => load())
</script>

<template>
  <section aria-label="论文管理">
    <h3>论文管理</h3>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>

    <!-- 论文列表视图 -->
    <template v-if="!detail">
      <!-- 搜索与状态筛选表单 -->
      <form class="actions" @submit.prevent="load(1)">
        <label>
          编号或标题
          <input
            v-model="keyword"
            maxlength="500"
            :disabled="busy"
            placeholder="输入论文编号或中英文标题"
          >
        </label>
        <label>
          论文状态
          <select v-model="status" :disabled="busy">
            <option value="">全部状态</option>
            <option v-for="(label, value) in statuses" :key="value" :value="value">
              {{ label }}
            </option>
          </select>
        </label>
        <button :disabled="busy">查询</button>
      </form>

      <details class="inline-help">
        <summary>论文状态说明</summary>
        <p>“评审意见已返回”表示至少收到一份正式意见，完整情况可在“评审意见”中查看。</p>
      </details>

      <!-- 论文数据表格 -->
      <p v-if="result">共 {{ result.total }} 篇论文</p>
      <div v-if="result" class="table-scroll">
        <table>
          <thead>
            <tr>
              <th>编号 / 类型</th>
              <th>论文标题</th>
              <th>作者</th>
              <th>投稿日期</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="paper in result.items" :key="paper.id">
              <td>
                {{ paper.paper_number }}<br>{{ paperTypes[paper.paper_type] }}
              </td>
              <td>
                <button class="text-link" :disabled="busy" @click="open(paper)">
                  {{ paper.title_zh }}
                </button>
              </td>
              <td>{{ paper.author_names }}</td>
              <td>{{ formatPaperDate(paper.created_at) }}</td>
              <td>{{ statuses[paper.status] }}</td>
              <td>
                <button class="text-link" :disabled="busy" @click="open(paper, 'reviews')">
                  评审意见
                </button><br>
                <template v-if="paper.body_file_id">
                  <a :href="`/api/files/${paper.body_file_id}/content`" target="_blank" rel="noopener">预览</a>
                  ·
                  <a :href="`/api/files/${paper.body_file_id}/content?disposition=attachment`">下载</a>
                </template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <p v-if="result && !result.items.length">没有符合条件的论文。</p>

      <!-- 分页导航 -->
      <div v-if="result" class="actions">
        <button class="secondary" :disabled="busy || page <= 1" @click="load(page - 1)">
          上一页
        </button>
        <span>第 {{ page }} / {{ Math.max(1, Math.ceil(result.total / 10)) }} 页</span>
        <button class="secondary" :disabled="busy || page * 10 >= result.total" @click="load(page + 1)">
          下一页
        </button>
      </div>
    </template>

    <!-- 论文详情与管理标签页 -->
    <template v-else>
      <button class="secondary" :disabled="busy || childBusy" @click="detail = null; load(page)">
        返回论文列表
      </button>

      <nav class="module-tabs" aria-label="论文信息">
        <button
          v-for="[key, label] in [['detail', '原稿详情'], ['reviews', '评审意见'], ['decision', '录用与定稿']]"
          :key="key"
          :class="{ active: tab === key }"
          :disabled="busy || childBusy"
          @click="tab = key"
        >
          {{ label }}
        </button>
      </nav>

      <PaperDetail v-if="tab === 'detail'" :paper="detail" />
      <PaperReviews
        v-if="tab === 'reviews'"
        :key="detail.id"
        :paper-id="detail.id"
        :conference-id="conferenceId"
        @busy="setChildBusy"
        @session-expired="emit('session-expired')"
      />
      <DecisionPanel
        v-if="tab === 'decision'"
        :key="detail.id"
        :paper-id="detail.id"
        :conference-id="conferenceId"
        @busy="setChildBusy"
        @session-expired="emit('session-expired')"
      />
    </template>
  </section>
</template>

<style scoped>
.table-scroll { overflow-x: auto; margin: 20px 0; }
table { width: 100%; border-collapse: collapse; min-width: 760px; }
th, td { padding: 12px 10px; text-align: left; border-bottom: 1px solid #ddd; vertical-align: top; }
.text-link { background: none; border: 0; padding: 0; color: #426d7c; text-align: left; font: inherit; cursor: pointer; }
.text-link:hover { text-decoration: underline; }
</style>
