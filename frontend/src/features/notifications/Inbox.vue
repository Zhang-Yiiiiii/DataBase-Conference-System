<script setup>
import { formatDateTime } from '../../utils/datetime.js'
import Pagination from '../../components/Pagination.vue'
import { ref, watch } from 'vue'
import RefreshButton from '../../components/RefreshButton.vue'
import { listNotifications, readNotification } from '../../api/notifications.js'
import { useRequest } from '../../utils/useRequest.js'

const props = defineProps({ disabled: Boolean })
const emit = defineEmits(['busy', 'session-expired', 'unread'])
const { busy, error, run } = useRequest(props, emit)
const messages = ref({ items: [], total: 0, unread_count: 0, page: 1 })

// 切换页码或刷新时同步顶栏未读数量。
function loadMessages(page = 1) {
  return run(async () => {
    messages.value = await listNotifications(page)
    emit('unread', messages.value.unread_count)
  })
}

// 已读更新成功后替换当前消息，未读总数只在第一次标记时减少并同步顶栏。
function markRead(message) {
  return run(async () => {
    const saved = await readNotification(message.id)
    if (!message.read_at) {
      messages.value.unread_count = Math.max(0, messages.value.unread_count - 1)
      emit('unread', messages.value.unread_count)
    }
    Object.assign(message, saved)
  })
}

// 登录状态恢复后再加载消息。
let started = false
watch(() => props.disabled, disabled => {
  if (!disabled && !started) {
    started = true
    loadMessages()
  }
}, { immediate: true })
</script>

<template>
  <section aria-label="站内消息" :aria-busy="busy">
    <p class="breadcrumb"><a href="#home">首页</a> / 站内消息</p>
    <p v-if="error" role="alert" class="form-error">{{ error }}</p>
    <div class="refresh-heading">
      <h2>
        站内消息
        <span class="status-badge" :class="{ published: !messages.unread_count }">
          {{ messages.unread_count ? `${messages.unread_count} 条未读` : '全部已读' }}
        </span>
      </h2>
      <RefreshButton label="刷新消息" :busy="busy" :disabled="busy || disabled" @click="loadMessages(messages.page)" />
    </div>

    <p v-if="!messages.total">暂无消息。</p>
    <ul class="task-list">
      <li v-for="message in messages.items" :key="message.id" :class="{ 'unread-item': !message.read_at }">
        <div class="task-top">
          <strong>{{ message.title }}</strong>
          <span class="status-badge" :class="message.read_at ? 'muted' : ''">
            {{ message.read_at ? '已读' : '未读' }}
          </span>
        </div>
        <p class="text-content">{{ message.content }}</p>
        <small>{{ formatDateTime(message.created_at) }}</small>

        <div class="actions">
          <a v-if="message.task_id" :href="`#reviews/${message.conference_id}`">前往审稿工作台</a>
          <button
            v-if="!message.read_at"
            class="secondary"
            :disabled="busy || disabled"
            @click="markRead(message)"
          >
            标记已读
          </button>
        </div>
      </li>
    </ul>

    <Pagination :page="messages.page" :total="messages.total" :disabled="busy || disabled" @change="loadMessages" />
  </section>
</template>

<style scoped>
.task-list { list-style: none; padding: 0; }
.task-list > li { border-bottom: 1px solid #e3e3e3; padding: 20px 0; margin: 0; }
.task-list > li.unread-item { border-left: 3px solid #8b1d16; padding-left: 16px; background: #fffaf9; }
.task-top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; }
.text-content { white-space: pre-wrap; overflow-wrap: anywhere; }
small { color: #687177; font-weight: normal; }
</style>
