<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { ref, watch } from 'vue'
import { listReviewerConferences, getReviewerProfile, updateReviewerProfile } from '../../api/reviewers.js'

// 组件属性与事件
const props = defineProps({ disabled: Boolean })
const emit = defineEmits(['busy', 'session-expired'])

// 列表与当前编辑会议的审稿资料状态
const result = ref({ items: [], total: 0, page: 1 })
const selected = ref(null)
const form = ref(null)
const etag = ref('') // 并发更新校验标识
const assigned = ref(0) // 已分配篇数，同时作为容量下限
const busy = ref(false)
const error = ref('')
const notice = ref('')

let started = false

// 同步父页面的忙碌状态，失败保留当前输入，登录失效交给账号组件。
async function run(action) {
  if (busy.value || props.disabled) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''
  try {
    await action()
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '请求失败，请重试。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 分页加载我加入审稿人名单的会议
function load(page = 1) {
  return run(async () => {
    result.value = await listReviewerConferences(page)
  })
}

/** 仅在请求成功后切换会议，重载会替换当前尚未保存的输入。 */
function select(conference) {
  return run(async () => {
    const loaded = await getReviewerProfile(conference.conference_id)
    selected.value = conference
    applyProfile(loaded)
  })
}

// 将接口返回的评审资料回填到表单
function applyProfile(loaded) {
  form.value = {
    review_capacity: loaded.data.review_capacity,
    keywords: loaded.data.keywords.map(item => ({ ...item })),
  }
  assigned.value = loaded.data.assigned_count
  etag.value = loaded.etag
}

// 保存当前会议的审稿容量与领域关键词
function save() {
  return run(async () => {
    applyProfile(await updateReviewerProfile(selected.value.conference_id, form.value, etag.value))
    notice.value = '会议评审资料已保存。'
  })
}

// 父页面解除禁用后自动加载首屏数据
watch(() => props.disabled, disabled => {
  if (!disabled && !started) {
    started = true
    load()
  }
}, { immediate: true })
</script>

<template>
  <section class="reviewer-profile" aria-label="我的审稿会议" :aria-busy="busy">
    <!-- 顶部标题与刷新 -->
    <div class="refresh-heading">
      <h3>我的审稿会议</h3>
      <RefreshButton label="刷新会议" :busy="busy" :disabled="busy || disabled" @click="load(result.page)" />
    </div>

    <!-- 错误与操作反馈 -->
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <!-- 审稿会议列表与分页 -->
    <ul>
      <li v-for="conference in result.items" :key="conference.conference_id">
        <button class="secondary" :disabled="busy || disabled || !!selected" @click="select(conference)">
          {{ conference.conference_name }}
        </button>
      </li>
    </ul>
    <p v-if="!result.total">你尚未加入会议审稿人名单。</p>
    <div v-if="result.total" class="actions">
      <span>共 {{ result.total }} 场</span>
      <button class="secondary" :disabled="busy || disabled || result.page <= 1" @click="load(result.page - 1)">
        上一页
      </button>
      <button class="secondary" :disabled="busy || disabled || result.page * 10 >= result.total" @click="load(result.page + 1)">
        下一页
      </button>
    </div>

    <!-- 单场会议的审稿资料编辑表单 -->
    <form v-if="selected && form" @submit.prevent="save">
      <h4>{{ selected.conference_name }}</h4>
      <p>已分配 {{ assigned }} 篇</p>
      <fieldset :disabled="busy || disabled">
        <legend>评审领域与容量</legend>
        <label for="review-capacity">审稿总容量（篇）</label>
        <input
          id="review-capacity"
          v-model.number="form.review_capacity"
          type="number"
          :min="assigned"
          max="2147483647"
          step="1"
          required
        />

        <p class="form-hint">中英文关键词成对填写，最多100组，英文不可重复。</p>
        <details class="inline-help">
          <summary>关键词长度限制</summary>
          <p>每个词最多100个UTF-8字节，常见中文约33字；英文不区分大小写。</p>
        </details>

        <div v-for="(keyword, index) in form.keywords" :key="index" class="keyword-row">
          <label>
            中文关键词
            <input v-model="keyword.keyword_zh" maxlength="100" required />
          </label>
          <label>
            英文关键词
            <input v-model="keyword.keyword_en" maxlength="100" required />
          </label>
          <button type="button" class="secondary" @click="form.keywords.splice(index, 1)">移除</button>
        </div>

        <button
          type="button"
          class="secondary"
          :disabled="form.keywords.length >= 100"
          @click="form.keywords.push({keyword_zh:'',keyword_en:''})"
        >
          添加关键词
        </button>
        <p v-if="!form.keywords.length" class="form-hint">未填写领域时，后续自动分配无法匹配该审稿人。</p>

        <div class="actions">
          <button>保存</button>
          <button type="button" class="secondary" @click="select(selected)">重新加载（覆盖输入）</button>
          <button type="button" class="secondary" @click="selected = null; form = null">关闭</button>
        </div>
      </fieldset>
    </form>
  </section>
</template>

<style scoped>
.reviewer-profile { margin-top: 28px; border-top: 1px solid #e3e3e3; padding-top: 16px; }
fieldset { min-width: 0; border: 1px solid #e3e3e3; border-radius: 3px; padding: 16px; }
.keyword-row { display: flex; flex-wrap: wrap; align-items: end; gap: 12px; margin: 12px 0; }
.keyword-row label { flex: 1; min-width: 120px; }
</style>
