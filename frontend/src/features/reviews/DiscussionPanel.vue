<script setup>
import { confirmAction } from '../../components/confirmation.js'
import RefreshButton from '../../components/RefreshButton.vue'
import { ref, watch } from 'vue'
import { getDiscussion, postReply } from '../../api/reviews.js'
import { reviewDimensions, recommendations, rejectionReasons } from './initialForm.js'

const props = defineProps({ taskId: { type: String, required: true }, disabled: Boolean, showClose: { type: Boolean, default: true } })
const emit = defineEmits(['busy', 'session-expired', 'close'])
const discussion = ref(null)
const content = ref('')
const error = ref('')
const notice = ref('')
const busy = ref(false)
const uncertain = ref(false)
let started = false

/** 发送后刷新讨论；网络结果未知时先核对列表，避免直接重发。失败保留输入。 */
async function run(send = false, page = 1) {
  if (busy.value || props.disabled || (send && uncertain.value)) return
  busy.value = true
  emit('busy', true)
  error.value = notice.value = ''
  try {
    discussion.value = send ? await postReply(props.taskId, content.value) : await getDiscussion(props.taskId, page)
    if (send) { content.value = ''; notice.value = '回复已发表，对方刷新即可查看。' }
    else if (uncertain.value) notice.value = '已重新读取讨论，请核对上一条回复是否已发表。'
    uncertain.value = false
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    if (send && (!failure.status || failure.status >= 500)) uncertain.value = true
    error.value = uncertain.value ? '发送结果尚未确认，请先刷新讨论核对最新回复。' : failure.message || '读取失败，请重试。'
  } finally { busy.value = false; emit('busy', false) }
}

async function close() {
  if (content.value.trim() && !await confirmAction('回复尚未发表，确认关闭？')) return
  emit('close')
}

// 由外面的收起按钮调用，沿用未发表回复的确认。
defineExpose({ close })

watch(() => props.disabled, disabled => {
  if (!disabled && !started) { started = true; run() }
}, { immediate: true })
</script>

<template>
  <section class="discussion" aria-label="初审意见与讨论" :aria-busy="busy">
    <div class="refresh-heading"><h4>初审意见与讨论</h4><RefreshButton label="刷新讨论" :busy="busy" :disabled="busy || disabled" @click="run(false, discussion ? Math.max(1, Math.ceil(discussion.total / 20)) : 1)" /></div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p><p v-if="notice" class="form-notice" role="status">{{ notice }}</p>
    <div v-if="showClose" class="actions"><button class="secondary" :disabled="busy || disabled" @click="close">关闭讨论</button></div>
    <template v-if="discussion">
      <h5>审稿人 {{ discussion.review.anonymous_code }}</h5>
      <p>{{ discussion.review.published_at ? '意见已发布' : '已提交，尚未向作者发布' }} · 回复截止：{{ new Date(discussion.due_at).toLocaleString() }}</p>
      <dl><template v-for="[key,label,options] in reviewDimensions" :key="key"><dt>{{ label }}</dt><dd>{{ options[discussion.review.form[key] - 1] }}</dd></template></dl>
      <p><strong>录用建议：</strong>{{ recommendations.find(([value]) => value === discussion.review.form.recommendation)?.[1] }}</p>
      <ul><li v-for="[key,label] in rejectionReasons.filter(([key]) => discussion.review.form[key])" :key="key">{{ label }}</li></ul>
      <p class="body">{{ discussion.review.form.comments }}</p>
      <h5>讨论记录</h5>
      <p v-if="!discussion.total">暂无回复。</p>
      <ol class="replies"><li v-for="reply in discussion.items" :key="reply.id"><strong>{{ reply.role === 'author' ? '作者' : `审稿人 ${discussion.review.anonymous_code}` }}</strong><small>{{ new Date(reply.created_at).toLocaleString() }}</small><p class="body">{{ reply.content }}</p></li></ol>
      <div v-if="discussion.total" class="actions"><span>共 {{ discussion.total }} 条</span><button class="secondary" :disabled="busy || disabled || discussion.page <= 1" @click="run(false, discussion.page - 1)">上一页</button><button class="secondary" :disabled="busy || disabled || discussion.page * 20 >= discussion.total" @click="run(false, discussion.page + 1)">下一页</button></div>
      <p v-if="discussion.lock_reason">{{ discussion.lock_reason }}，讨论只读。</p>
      <form v-if="discussion.can_reply" @submit.prevent="run(true)">
        <label>回复内容<textarea v-model="content" rows="5" maxlength="5000" :disabled="busy || disabled" /></label>
        <p>{{ content.length }} / 5000 字符。发表后不可修改，更正请新增回复。</p>
        <button :disabled="busy || disabled || uncertain || !content.trim()">发表回复</button>
      </form>
    </template>
  </section>
</template>

<style scoped>
.discussion { border: 1px solid #e3e3e3; border-radius: 3px; padding: 16px; margin: 16px 0; }
dl { display: grid; grid-template-columns: minmax(90px, 1fr) 3fr; gap: 8px; }
dd { margin: 0; }
.body { white-space: pre-wrap; overflow-wrap: anywhere; }
.replies { list-style: none; padding: 0; }
.replies li { border-top: 1px solid #e3e3e3; padding: 12px 0; }
small { display: block; color: #687177; margin-top: 6px; }
textarea { display: block; box-sizing: border-box; width: 100%; padding: 10px; font: inherit; }
</style>
