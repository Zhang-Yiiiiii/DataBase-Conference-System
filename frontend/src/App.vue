<script setup>
import { onMounted, ref } from 'vue'
import { getHealth } from './api/health'
import AccountPanel from './features/auth/AccountPanel.vue'
import PublicConferences from './features/conferences/PublicConferences.vue'
import ConfirmationDialog from './components/ConfirmationDialog.vue'

const loading = ref(false)
const available = ref(false)
const message = ref('正在连接服务…')

// 检查后端及数据库状态，并更新页面提示
async function checkConnection() {
  loading.value = true
  try {
    await getHealth()
    available.value = true
    message.value = '连接成功'
  } catch {
    available.value = false
    message.value = '服务暂时不可用，请稍后重试。'
  } finally {
    loading.value = false
  }
}

onMounted(checkConnection)
</script>

<template>
  <ConfirmationDialog />
  <div class="page">
    <header class="header">
      <a class="brand" href="/">学术会议系统</a>
      <span class="tag">开发预览</span>
    </header>
    <main>
      <p class="eyebrow">ACADEMIC CONFERENCES</p>
      <h1>交流思想，<br />连接新的发现。</h1>
      <p class="intro">汇集会议资讯、论文投稿与同行评审。</p>
      <section class="status-card" aria-labelledby="status-title">
        <div>
          <h2 id="status-title">服务状态</h2>
          <p class="status" role="status" :class="{ success: available && !loading }">
            <span class="dot" aria-hidden="true"></span>
            {{ loading ? '正在检查连接…' : message }}
          </p>
        </div>
        <button :disabled="loading" @click="checkConnection">
          {{ loading ? '检查中…' : '重新检查' }}
        </button>
      </section>
      <AccountPanel />
      <PublicConferences />
    </main>
    <footer>学术会议系统 · 数据库课程项目</footer>
  </div>
</template>
