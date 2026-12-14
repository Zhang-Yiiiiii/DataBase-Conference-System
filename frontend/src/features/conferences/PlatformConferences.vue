<script setup>
import Pagination from '../../components/Pagination.vue'
import { useRequest } from '../../utils/useRequest.js'
import { confirmAction } from '../../components/confirmation.js'
import { ref, watch } from 'vue'
import { request } from '../../api/client.js'
import UserSelector from './UserSelector.vue'

// 组件属性与事件
const props = defineProps({ disabled: Boolean, refreshKey: Number })
const emit = defineEmits(['busy', 'session-expired', 'permission-denied'])

// 面板展开与搜索状态
const opened = ref(false)
const { busy, error, run } = useRequest(props, emit)
const q = ref('') // 会议名称查询关键词

// 会议列表与管理员编辑状态
const result = ref({ items: [], total: 0, page: 1 })
const editing = ref(null) // 当前正在调整管理员的会议对象
const selected = ref([]) // 已勾选的会议管理员列表

// 按页加载平台全部会议
async function reload(page = 1) {
  result.value = await request(`/platform/conferences?${new URLSearchParams({ page, q: q.value })}`)
}

// 打开某场会议的管理员调整面板
function edit(item) {
  editing.value = item
  selected.value = [...item.admins]
}

// 保存调整后的会议管理员名单
function save() {
  run(async () => {
    await request(`/platform/conferences/${editing.value.id}/admins`, {
      method: 'PUT',
      data: { user_ids: selected.value.map(item => item.id) },
      headers: { 'If-Match': editing.value.etag },
    })
    editing.value = null
    await reload(result.value.page)
  })
}

// 删除尚未发布的空会议
async function remove(item) {
  if (!await confirmAction(`确认删除“${item.name}”？仅空会议可以删除。`)) return
  run(async () => {
    await request(`/platform/conferences/${item.id}`, {
      method: 'DELETE',
      data: {},
      headers: { 'If-Match': item.etag },
    })
    await reload()
  })
}
// 创建会议后刷新已经展开的列表。
watch(() => props.refreshKey, () => {
  if (opened.value) run(() => reload())
})
</script>

<template>
  <section class="platform-conferences">
    <!-- 标题与折叠开关 -->
    <h2>平台会议管理</h2>
    <button
      class="secondary"
      :disabled="busy || disabled"
      @click="opened = !opened; opened && run(() => reload())"
    >
      {{ opened ? '收起' : '查看全部会议' }}
    </button>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>

    <template v-if="opened">
      <!-- 会议查询表单 -->
      <form @submit.prevent="run(() => reload())">
        <label>
          会议名称
          <input v-model="q" maxlength="200">
        </label>
        <button :disabled="busy || disabled">查询</button>
      </form>

      <!-- 会议列表 -->
      <article v-for="item in result.items" :key="item.id">
        <strong>{{ item.name }}</strong> ·
        <span class="status-badge" :class="{ published: item.is_published }">
          ● {{ item.is_published ? '已发布' : '未发布' }}
        </span>
        <p>管理员：{{ item.admins.map(admin => admin.name || admin.email).join('、') }}</p>
        <button class="secondary" :disabled="busy || disabled" @click="edit(item)">调整管理员</button>
        <button class="secondary" :disabled="busy || disabled || !!item.published_at" @click="remove(item)">
          删除空会议
        </button>
      </article>

      <!-- 会议列表分页 -->
      <Pagination :page="result.page" :total="result.total" :disabled="busy || disabled" @change="page => run(() => reload(page))" />

      <!-- 会议管理员调整面板 -->
      <section v-if="editing">
        <h3>调整“{{ editing.name }}”的管理员</h3>
        <p class="form-hint">至少保留一人。移除后，该用户将失去本会议管理权限。</p>

        <UserSelector
          :key="editing.id"
          v-model="selected"
          :disabled="busy || disabled"
          @busy="emit('busy', $event)"
          @session-expired="emit('session-expired')"
          @permission-denied="emit('permission-denied')"
        />

        <button :disabled="busy || disabled || !selected.length" @click="save">保存管理员</button>
        <button class="secondary" :disabled="busy || disabled" @click="editing = null">取消</button>
      </section>
    </template>
  </section>
</template>
<style scoped>
.platform-conferences { margin-top:0; } article { padding:16px 0; border-bottom:1px solid #e3e3e3; } form { margin:16px 0; } button { margin:4px; } label { display:grid; gap:6px; }
</style>
