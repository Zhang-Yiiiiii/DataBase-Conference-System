<script setup>
import { confirmAction } from '../../components/confirmation.js'
import RefreshButton from '../../components/RefreshButton.vue'
import { onMounted, ref } from 'vue'
import { request } from '../../api/client.js'
const props = defineProps({ conferenceId: { type: String, required: true } })
const emit = defineEmits(['busy', 'close', 'session-expired'])
const result = ref({ items: [], total: 0, page: 1 }), busy = ref(false), status = ref(''), error = ref(''), notice = ref('')
const labels = { pending: '等待发送', sending: '正在发送', sent: '发送成功', failed: '发送失败', uncertain: '结果待确认', cancelled: '已取消' }
async function load(page = 1, retryItem = null) {
  if (busy.value) return
  if (retryItem && !await confirmAction(retryItem.status === 'uncertain' ? '此前投递结果不确定，重试可能重复送达，是否继续？' : '确认重新安排发送？')) return
  busy.value = true; emit('busy', true); error.value = ''; notice.value = ''
  try {
    if (retryItem) {
      await request(`/manage/conferences/${props.conferenceId}/mail-tasks/${retryItem.id}/retry`, { method: 'POST', data: {} })
      notice.value = '已安排重新发送。'
    }
    const params = new URLSearchParams({ page })
    if (status.value) params.set('status', status.value)
    result.value = await request(`/manage/conferences/${props.conferenceId}/mail-tasks?${params}`)
  } catch (failure) { error.value = failure.message; if (failure.status === 401) emit('session-expired') }
  finally { busy.value = false; emit('busy', false) }
}
onMounted(() => load())
</script>
<template>
  <section class="mail-tasks">
    <div class="refresh-heading"><h3>业务邮件投递状态</h3><RefreshButton label="刷新" :busy="busy" :disabled="busy" @click="load(result.page)" /></div><details class="inline-help"><summary>投递状态说明</summary><p>“发送成功”表示邮件服务器已接受投递，不代表收件人已阅读。初始密码重发和密码找回请使用登录页入口。</p></details>
    <div class="actions"><select v-model="status" :disabled="busy" aria-label="邮件状态" @change="load()"><option value="">全部状态</option><option v-for="(label,key) in labels" :key="key" :value="key">{{ label }}</option></select><button class="secondary" :disabled="busy" @click="emit('close')">关闭</button></div>
    <p v-if="error" role="alert" class="form-error">{{ error }}</p><p v-if="notice" class="form-notice" role="status">{{ notice }}</p>
    <article v-for="item in result.items" :key="item.id"><strong>{{ item.subject }}</strong><p>{{ item.recipient_email }} · {{ labels[item.status] }} · 本轮尝试 {{ item.attempt_count }} 次</p><p v-if="item.last_error">{{ item.last_error }}</p><small>创建时间：{{ new Date(item.created_at).toLocaleString() }}</small><button v-if="['failed','uncertain'].includes(item.status)" class="secondary" :disabled="busy" @click="load(result.page,item)">重新发送</button></article>
    <p v-if="!result.items.length">暂无符合条件的业务邮件。</p>
    <div class="actions"><span>共 {{ result.total }} 条 · 第 {{ result.page }} 页</span><button class="secondary" :disabled="busy || result.page <= 1" @click="load(result.page - 1)">上一页</button><button class="secondary" :disabled="busy || result.page * 10 >= result.total" @click="load(result.page + 1)">下一页</button></div>
  </section>
</template>
<style scoped>
.mail-tasks { margin-top:24px; border:1px solid #e3e3e3; border-radius: 3px; padding:20px; } .actions { display:flex; align-items:center; flex-wrap:wrap; gap:10px; margin:12px 0; } article { padding:16px 0; border-top:1px solid #e3e3e3; overflow-wrap:anywhere; } article button { margin-left:12px; }
</style>
