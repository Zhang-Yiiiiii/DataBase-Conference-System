<script setup>
import Pagination from '../../components/Pagination.vue'
import { onMounted, ref, useId } from 'vue'
import { searchUsers } from '../../api/conferences.js'
import { useRequest } from '../../utils/useRequest.js'

const props = defineProps({ disabled: Boolean })
const emit = defineEmits(['busy', 'session-expired', 'permission-denied'])
const selected = defineModel({ type: Array, required: true })
const searchId = useId()
const keyword = ref('')
const searched = ref('')
const users = ref({ items: [], total: 0, page: 1 })
const { busy, error, run } = useRequest(props, emit)

// 翻页沿用上次查询的关键词，已选管理员独立于候选列表。
function loadUsers(page = 1, query = keyword.value.trim()) {
  return run(async () => {
    users.value = await searchUsers(query, page)
    searched.value = query
  })
}

// 按账号编号增删已选管理员，避免跨页重复选择。
function toggleUser(user) {
  selected.value = selected.value.some(item => item.id === user.id)
    ? selected.value.filter(item => item.id !== user.id)
    : [...selected.value, user]
}

onMounted(() => loadUsers())
</script>

<template>
  <section>
    <p v-if="error" role="alert" class="form-error">{{ error }}</p>
    <h3>会议管理员 <span class="form-hint">已选择 {{ selected.length }} 人</span></h3>
    <p class="form-hint">至少选择一人，可按姓名或邮箱搜索已注册用户。</p>
    <ul v-if="selected.length" class="selected-admins" aria-label="已选管理员">
      <li v-for="user in selected" :key="user.id">
        <span>{{ user.name || '未填写姓名' }} · {{ user.email }}</span>
        <button
          type="button"
          class="secondary"
          :disabled="busy || disabled"
          :aria-label="`移除 ${user.email}`"
          @click="toggleUser(user)"
        >
          移除
        </button>
      </li>
    </ul>

    <!-- 候选用户搜索与列表 -->
    <form class="user-search" @submit.prevent="loadUsers()">
      <label :for="searchId">搜索用户</label>
      <div class="search-controls">
        <input :id="searchId" maxlength="200" v-model="keyword" :disabled="busy || disabled" placeholder="姓名或邮箱" />
        <button :disabled="busy || disabled">搜索</button>
      </div>
    </form>

    <p v-if="busy" class="form-hint" role="status">正在处理，请稍候…</p>
    <ul v-else-if="users.items.length" class="candidate-list" aria-label="候选管理员">
      <li v-for="user in users.items" :key="user.id">
        <label>
          <input
            type="checkbox"
            :checked="selected.some(item => item.id === user.id)"
            :disabled="busy || disabled"
            @change="toggleUser(user)"
          />
          <span>
            <strong>{{ user.name || '未填写姓名' }}</strong>
            <small>{{ user.email }}</small>
          </span>
        </label>
      </li>
    </ul>
    <p v-else class="form-hint">没有找到匹配的用户，请更换关键词搜索。</p>

    <Pagination :page="users.page" :total="users.total" :disabled="busy || disabled" @change="loadUsers($event, searched)" />
  </section>
</template>

<style scoped>
h3 { margin: 26px 0 0; font-size: 16px; }
.user-search { max-width: none; }
.search-controls { display: flex; align-items: center; gap: 10px; }
.search-controls input { min-width: 0; }
.candidate-list, .selected-admins { list-style: none; padding: 0; margin: 16px 0; }
.candidate-list li { border-bottom: 1px solid #e9e9e9; }
.candidate-list label { display: flex; align-items: center; gap: 12px; padding: 12px 0; margin: 0; cursor: pointer; }
.candidate-list input { width: 18px; height: 18px; flex-shrink: 0; accent-color: #476f80; }
.candidate-list span { min-width: 0; overflow-wrap: anywhere; }
.candidate-list small { display: block; margin-top: 5px; color: #73787b; }
.selected-admins li { display: flex; gap: 12px; align-items: center; justify-content: space-between; background: #fffefc; padding: 10px; margin-bottom: 8px; border-radius: 3px; }
.selected-admins span { overflow-wrap: anywhere; min-width: 0; font-size: 14px; }
</style>
