<script setup>
import { computed, ref } from 'vue'
import { route, navigate } from './navigation.js'
import AccountPanel from './features/auth/AccountPanel.vue'
import HomePage from './features/conferences/HomePage.vue'
import PublicConferences from './features/conferences/PublicConferences.vue'
import ConfirmationDialog from './components/ConfirmationDialog.vue'
const mainContent = ref(null)
const session = ref(null), search = ref(''), busy = ref(false), unread = ref(0)
const publicPage = computed(() => ['home', 'conferences', 'conference'].includes(route.value.page))
const links = [['home', '首页'], ['papers', '我的投稿'], ['reviews', '我的审稿'], ['registrations', '参会报名']]
function searchConferences() { navigate(`conferences?q=${encodeURIComponent(search.value.trim())}`) }
</script>
<template>
  <a class="skip-link" href="#main-content" @click.prevent="mainContent?.focus()">跳到主要内容</a>
  <ConfirmationDialog />
  <header class="site-header"><div class="header-inner">
    <a class="brand" href="#home">学术会议系统</a>
    <form class="site-search" role="search" @submit.prevent="searchConferences">
      <input v-model="search" type="search" aria-label="搜索会议名称" placeholder="搜索会议名称…">
      <button aria-label="搜索" :disabled="busy">搜索</button>
    </form>
    <nav aria-label="账号导航"><a href="#conferences">会议列表</a><a v-if="session" href="#messages">消息<span v-if="unread > 0" class="unread-badge" :aria-label="`未读 ${unread} 条`">{{ unread }}</span></a><a :href="session ? '#profile' : '#login'">{{ session ? (session.name || '个人账号') : '登录 / 注册' }}</a></nav>
  </div></header>
  <nav class="site-nav" aria-label="主导航"><div class="nav-inner">
    <a v-for="[path, label] in links" :key="path" :href="`#${path}`" :aria-current="route.page === path ? 'page' : undefined">{{ label }}</a>
    <a v-if="session" href="#manage" :aria-current="route.page === 'manage' ? 'page' : undefined">会议管理</a>
    <a v-if="session?.is_platform_admin" href="#platform" :aria-current="route.page === 'platform' ? 'page' : undefined">平台管理</a>
  </div></nav>
  <main id="main-content" ref="mainContent" class="page-content" tabindex="-1">
    <HomePage v-if="['home', 'conferences'].includes(route.page)" :key="session?.user_id || 'visitor'" :session="session" :directory="route.page === 'conferences'" :query="route.query.get('q') || ''" />
    <PublicConferences v-if="route.page === 'conference'" :key="route.id" />
    <AccountPanel :page="route.page" :conference-id="route.id" :public-page="publicPage" @session="session = $event" @busy="busy = $event" @unread="unread = $event" />
  </main>
  <footer class="site-footer">学术会议系统 <span>所有截止时间均为北京时间</span></footer>
</template>
