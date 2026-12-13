<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { ref, watch } from 'vue'
import { myGuestConferences, joinReviewer } from '../../api/program.js'

// 组件属性与事件
const props = defineProps({
  disabled: Boolean,
  conferenceId: { type: String, default: '' },
})
const emit = defineEmits(['busy', 'session-expired'])

// 列表与申请成为审稿人的表单状态
const items = ref([])
const selected = ref('') // 当前正在申请成为审稿人的会议 ID
const busy = ref(false)
const error = ref('')
const message = ref('')
const capacity = ref(3)
const keywords = ref([{ keyword_zh: '', keyword_en: '' }])

let started = false // 确保首次解除禁用时只自动加载一次

// 统一封装请求流程，同步父组件忙碌状态并处理登录失效
async function run(action) {
  if (busy.value || props.disabled) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  message.value = ''
  try {
    await action()
  } catch (failure) {
    error.value = failure.message
    if (failure.status === 401) emit('session-expired')
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 加载当前用户的嘉宾会议，可按 conferenceId 过滤单场会议
function load() {
  return run(async () => {
    items.value = (await myGuestConferences()).filter(
      item => !props.conferenceId || item.conference_id === props.conferenceId,
    )
  })
}

// 提交审稿资料并加入当前选中会议的审稿人名单
function join() {
  return run(async () => {
    await joinReviewer(selected.value, {
      review_capacity: capacity.value,
      keywords: keywords.value,
    })
    message.value = '已加入审稿人名单，可前往审稿资料设置容量和关键词。'
    const item = items.value.find(item => item.conference_id === selected.value)
    if (item) item.is_reviewer = true
    selected.value = ''
  })
}

// 父页面就绪后自动加载一次
watch(() => props.disabled, disabled => {
  if (!disabled && !started) {
    started = true
    load()
  }
}, { immediate: true })
</script>

<template>
  <section class="guest-conferences">
    <!-- 顶部标题与刷新 -->
    <div class="refresh-heading">
      <h2>我的嘉宾会议</h2>
      <RefreshButton label="刷新嘉宾会议" :busy="busy" :disabled="busy || disabled" @click="load" />
    </div>

    <!-- 状态提示 -->
    <p v-if="error" role="alert" class="form-error">{{ error }}</p>
    <p v-if="message" class="form-notice" role="status">{{ message }}</p>
    <p class="form-hint">嘉宾照片、简介及联系方式可在个人资料中修改。</p>

    <!-- 嘉宾会议列表 -->
    <p v-if="!items.length">暂无嘉宾会议。</p>
    <p v-for="item in items" :key="item.conference_id">
      {{ item.conference_name }} <span v-if="item.is_reviewer"> · 已是审稿人 · <a href="#reviewer-profile">修改审稿资料</a></span>
      <button v-else class="secondary" :disabled="busy || disabled" @click="selected = item.conference_id">
        申请成为审稿人
      </button>
    </p>

    <!-- 申请成为审稿人表单 -->
    <form v-if="selected" @submit.prevent="join">
      <fieldset :disabled="busy || disabled">
        <legend>填写审稿资料</legend>
        <label>
          可评审篇数
          <input v-model.number="capacity" type="number" required min="0" max="2147483647">
        </label>
        <div v-for="(keyword, index) in keywords" :key="index" class="keywords">
          <label>
            中文关键词
            <input v-model="keyword.keyword_zh" required maxlength="100">
          </label>
          <label>
            英文关键词
            <input v-model="keyword.keyword_en" required maxlength="100">
          </label>
          <button type="button" class="secondary" @click="keywords.splice(index, 1)">移除</button>
        </div>
        <button
          type="button"
          class="secondary"
          :disabled="keywords.length >= 100"
          @click="keywords.push({ keyword_zh: '', keyword_en: '' })"
        >
          增加关键词
        </button>
        <button type="submit">确认加入</button>
        <button type="button" class="secondary" @click="selected = ''">取消</button>
      </fieldset>
    </form>
  </section>
</template>

<style scoped>
.guest-conferences { margin-top:28px; border-top:1px solid #e3e3e3; padding-top:20px; } label { display:grid; gap:6px; } fieldset { border:0; padding:12px 0; } button { margin:6px; } .keywords { display:flex; flex-wrap:wrap; gap:12px; align-items:end; margin:12px 0; }
</style>
