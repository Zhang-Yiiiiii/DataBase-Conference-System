<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { onMounted, ref } from 'vue'
import { addReviewer, listReviewers } from '../../api/reviewers.js'
import { requestWithMetadata } from '../../api/client.js'
import ReviewerImport from './ReviewerImport.vue'
import ExpertPersonalEditor from './ExpertPersonalEditor.vue'

// 组件属性与事件
const props = defineProps({ conferenceId: { type: String, required: true } })
const emit = defineEmits(['close', 'busy', 'session-expired'])

// 审稿人列表与新增表单状态
const form = ref({ email: '', name: '', institution: '', department: '' })
const result = ref({ items: [], total: 0, page: 1 })
const expertId = ref('') // 当前正在编辑个人资料的专家编号

// 评审资料详情面板状态
const detail = ref(null)
const detailName = ref('')
const detailId = ref('')
const detailEtag = ref('') // 评审资料乐观锁版本标记

// 请求与反馈提示状态
const busy = ref(false)
const error = ref('')
const notice = ref('')

// 专家个人资料更新后，同步刷新列表中的对应项
function expertUpdated(profile) {
  const item = result.value.items.find(item => item.user_id === profile.id)
  if (item) Object.assign(item, profile)
}

// 请求期间同步父组件状态，阻止同时退出登录或关闭表单。
function setBusy(value) {
  busy.value = value
  emit('busy', value)
}

// 统一处理接口错误，401 时通知父组件登录失效
function report(failure) {
  if (failure.status === 401) emit('session-expired')
  error.value = failure.message || '请求失败，请重试。'
}

// 分页加载会议审稿人列表
async function load(page = 1) {
  if (busy.value) return
  setBusy(true)
  error.value = ''
  try {
    result.value = await listReviewers(props.conferenceId, page)
  } catch (failure) {
    report(failure)
  } finally {
    setBusy(false)
  }
}

// 读取该专家在本会议的领域和占用情况，接口继续检查管理员权限。
async function viewProfile(reviewer) {
  if (busy.value) return
  setBusy(true)
  error.value = ''
  try {
    const result = await requestWithMetadata(`/manage/conferences/${props.conferenceId}/reviewers/${reviewer.user_id}`)
    detail.value = result.data
    detailEtag.value = result.etag
    detailId.value = reviewer.user_id
    detailName.value = reviewer.name || reviewer.email
  } catch (failure) {
    report(failure)
  } finally {
    setBusy(false)
  }
}

/** 添加成功后更新列表；列表刷新失败仍明确保留添加成功的结果。 */
async function submit() {
  if (busy.value) return
  setBusy(true)
  error.value = ''
  notice.value = ''

  try {
    const saved = await addReviewer(props.conferenceId, form.value)
    notice.value = !saved.membership_created
      ? '该用户已是本会议审稿人。'
      : saved.account_created
        ? '审稿人已添加，初始密码邮件待发送。'
        : '审稿人已添加，沿用已有账号的密码和个人资料。'
    form.value = { email: '', name: '', institution: '', department: '' }

    try {
      result.value = await listReviewers(props.conferenceId)
    } catch {
      error.value = '添加已完成，列表刷新失败，请点击刷新。'
    }
  } catch (failure) {
    report(failure)
  } finally {
    setBusy(false)
  }
}

// 保存管理员编辑的审稿容量和关键词，沿用读取时的版本。
async function saveDetail() {
  setBusy(true)
  error.value = ''
  try {
    const result = await requestWithMetadata(`/manage/conferences/${props.conferenceId}/reviewers/${detailId.value}`, {
      method: 'PUT',
      headers: { 'If-Match': detailEtag.value },
      data: { review_capacity: detail.value.review_capacity, keywords: detail.value.keywords },
    })
    detail.value = result.data
    detailEtag.value = result.etag
    notice.value = '审稿资料已保存。'
  } catch (failure) {
    report(failure)
  } finally {
    setBusy(false)
  }
}

onMounted(() => load())
</script>

<template>
  <section class="reviewers" aria-label="会议审稿人管理" :aria-busy="busy">
    <!-- 标题栏与提示信息 -->
    <div class="refresh-heading">
      <h3>会议审稿人</h3>
      <RefreshButton label="刷新" :busy="busy" :disabled="busy" @click="load(result.page)" />
    </div>
    <p class="form-hint">新账号将收到初始密码邮件。添加后，请设置审稿容量和关键词。</p>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <!-- 批量导入组件 -->
    <ReviewerImport
      :conference-id="conferenceId"
      :disabled="busy"
      @busy="setBusy"
      @session-expired="emit('session-expired')"
      @imported="notice = '导入完成，请刷新列表。'"
    />

    <!-- 单个添加审稿人表单 -->
    <form @submit.prevent="submit">
      <fieldset :disabled="busy">
        <legend>添加审稿人</legend>
        <label for="reviewer-email">邮箱</label>
        <input id="reviewer-email" v-model="form.email" type="email" maxlength="254" required />

        <label for="reviewer-name">姓名</label>
        <input id="reviewer-name" v-model="form.name" maxlength="100" required />

        <label for="reviewer-institution">工作单位</label>
        <input id="reviewer-institution" v-model="form.institution" maxlength="200" required />

        <label for="reviewer-department">二级单位</label>
        <input id="reviewer-department" v-model="form.department" maxlength="200" required />

        <button>添加审稿人</button>
      </fieldset>
    </form>

    <!-- 专家个人资料与照片编辑 -->
    <ExpertPersonalEditor
      v-if="expertId"
      :key="expertId"
      :conference-id="conferenceId"
      :expert-id="expertId"
      @busy="setBusy"
      @updated="expertUpdated"
      @close="expertId = ''"
      @session-expired="emit('session-expired')"
    />

    <!-- 审稿人列表 -->
    <ul>
      <li v-for="reviewer in result.items" :key="reviewer.user_id">
        <strong>{{ reviewer.name || '待补充姓名' }}</strong> · {{ reviewer.email }}
        <p>{{ reviewer.institution || '待补充单位' }} · {{ reviewer.department || '待补充二级单位' }} · 审稿容量 {{ reviewer.review_capacity }}</p>
        <button class="secondary" :disabled="busy" @click="viewProfile(reviewer)">查看评审资料</button>
        <button class="secondary" :disabled="busy" @click="expertId = reviewer.user_id">编辑个人资料与照片</button>
      </li>
    </ul>
    <p v-if="!result.total && !busy">尚未添加审稿人。</p>

    <!-- 审稿容量与关键词编辑面板 -->
    <div v-if="detail">
      <h4>{{ detailName }}的评审资料</h4>
      <p>总容量 {{ detail.review_capacity }} · 已占用 {{ detail.assigned_count }} · 剩余 {{ detail.remaining_capacity }}</p>
      <form @submit.prevent="saveDetail">
        <fieldset :disabled="busy">
          <label>
            总容量
            <input v-model.number="detail.review_capacity" type="number" min="0" max="2147483647" required>
          </label>
          <div v-for="(keyword,index) in detail.keywords" :key="index">
            <label>
              中文关键词
              <input v-model="keyword.keyword_zh" required maxlength="100">
            </label>
            <label>
              英文关键词
              <input v-model="keyword.keyword_en" required maxlength="100">
            </label>
            <button type="button" class="secondary" @click="detail.keywords.splice(index,1)">移除</button>
          </div>
          <button
            type="button"
            class="secondary"
            :disabled="detail.keywords.length >= 100"
            @click="detail.keywords.push({keyword_zh:'',keyword_en:''})"
          >
            增加关键词
          </button>
          <button type="submit">保存审稿资料</button>
        </fieldset>
      </form>
    </div>

    <!-- 分页与关闭按钮 -->
    <div class="actions">
      <span>共 {{ result.total }} 人 · 第 {{ result.page }} 页</span>
      <button class="secondary" :disabled="busy || result.page <= 1" @click="load(result.page - 1)">上一页</button>
      <button class="secondary" :disabled="busy || result.page * 10 >= result.total" @click="load(result.page + 1)">下一页</button>
      <button class="secondary" :disabled="busy" @click="emit('close')">关闭</button>
    </div>
  </section>
</template>

<style scoped>
.reviewers { margin-top: 24px; overflow-wrap: anywhere; }
fieldset { border: 1px solid #e3e3e3; border-radius: 3px; padding: 16px; min-width: 0; }
ul { padding-left: 20px; }
li { margin: 14px 0; }
</style>
