<script setup>
import { confirmAction } from '../../components/confirmation.js'
import { ref } from 'vue'
import { request } from '../../api/client.js'
import { searchUsers } from '../../api/conferences.js'
const props = defineProps({ disabled: Boolean })
const emit = defineEmits(['busy', 'session-expired', 'updated'])
const opened = ref(false), busy = ref(false), error = ref(''), q = ref(''), userQuery = ref('')
const result = ref({ items: [], total: 0, page: 1 }), users = ref({ items: [], total: 0, page: 1 })
const editing = ref(null), selected = ref([])
async function run(action) {
  if (busy.value || props.disabled) return
  busy.value = true; emit('busy', true); error.value = ''
  try { await action() }
  catch (failure) { error.value = failure.message; if (failure.status === 401) emit('session-expired') }
  finally { busy.value = false; emit('busy', false) }
}
async function reload(page = 1) { result.value = await request(`/platform/conferences?${new URLSearchParams({ page, q: q.value })}`) }
function edit(item) {
  editing.value = item; selected.value = [...item.admins]
  run(async () => { users.value = await searchUsers(userQuery.value, 1) })
}
function toggle(user) {
  selected.value = selected.value.some(item => item.id === user.id) ? selected.value.filter(item => item.id !== user.id) : [...selected.value, user]
}
function save() {
  run(async () => {
    await request(`/platform/conferences/${editing.value.id}/admins`, { method: 'PUT', data: { user_ids: selected.value.map(item => item.id) }, headers: { 'If-Match': editing.value.etag } })
    editing.value = null; await reload(result.value.page); emit('updated')
  })
}
async function remove(item) {
  if (!await confirmAction(`确认删除“${item.name}”？仅空会议可以删除。`)) return
  run(async () => {
    await request(`/platform/conferences/${item.id}`, { method: 'DELETE', data: {}, headers: { 'If-Match': item.etag } })
    await reload(); emit('updated')
  })
}
</script>
<template>
  <section class="platform-conferences">
    <h2>平台会议管理</h2><button class="secondary" :disabled="busy || disabled" @click="opened = !opened; opened && run(() => reload())">{{ opened ? '收起' : '查看全部会议' }}</button>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <template v-if="opened">
      <form @submit.prevent="run(() => reload())"><label>会议名称<input v-model="q" maxlength="200"></label><button :disabled="busy || disabled">查询</button></form>
      <article v-for="item in result.items" :key="item.id"><strong>{{ item.name }}</strong> · <span class="status-badge" :class="{ published: item.is_published }">● {{ item.is_published ? '已发布' : '未发布' }}</span><p>管理员：{{ item.admins.map(admin => admin.name || admin.email).join('、') }}</p><button class="secondary" :disabled="busy || disabled" @click="edit(item)">调整管理员</button><button class="secondary" :disabled="busy || disabled || !!item.published_at" @click="remove(item)">删除空会议</button></article>
      <div class="actions"><span>共 {{ result.total }} 场 · 第 {{ result.page }} 页</span><button class="secondary" :disabled="busy || disabled || result.page <= 1" @click="run(() => reload(result.page - 1))">上一页</button><button class="secondary" :disabled="busy || disabled || result.page * 10 >= result.total" @click="run(() => reload(result.page + 1))">下一页</button></div>
      <section v-if="editing">
        <h3>调整“{{ editing.name }}”的管理员</h3><p class="form-hint">至少保留一人。移除后，该用户将失去本会议管理权限。</p>
        <div class="actions"><button v-for="user in selected" :key="user.id" class="secondary" :disabled="busy || disabled" @click="toggle(user)">{{ user.name || user.email }} ×</button></div>
        <form @submit.prevent="run(async () => { users = await searchUsers(userQuery, 1) })"><label>查找账号<input v-model="userQuery" maxlength="200" placeholder="姓名或邮箱"></label><button :disabled="busy || disabled">查找</button></form>
        <label v-for="user in users.items" :key="user.id" class="check"><input type="checkbox" :checked="selected.some(item => item.id === user.id)" :disabled="busy || disabled" @change="toggle(user)">{{ user.name || '未填写姓名' }} · {{ user.email }}</label>
        <div class="actions"><button class="secondary" :disabled="busy || disabled || users.page <= 1" @click="run(async () => { users = await searchUsers(userQuery, users.page - 1) })">上一页账号</button><button class="secondary" :disabled="busy || disabled || users.page * 10 >= users.total" @click="run(async () => { users = await searchUsers(userQuery, users.page + 1) })">下一页账号</button></div>
        <button :disabled="busy || disabled || !selected.length" @click="save">保存管理员</button><button class="secondary" :disabled="busy || disabled" @click="editing = null">取消</button>
      </section>
    </template>
  </section>
</template>
<style scoped>
.platform-conferences { margin-top:0; } article { padding:16px 0; border-bottom:1px solid #e3e3e3; } form { margin:16px 0; } button { margin:4px; } label { display:grid; gap:6px; } .actions,.check { display:flex; align-items:center; flex-wrap:wrap; gap:10px; } .check input { width:auto; }
</style>
