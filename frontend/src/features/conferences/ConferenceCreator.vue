<script setup>
import { computed, ref } from 'vue'
import { createConference, searchUsers } from '../../api/conferences'

// 组件属性与事件
const props = defineProps({ disabled: Boolean })
const emit = defineEmits(['session-expired', 'permission-denied', 'busy', 'created'])

// 表单与候选用户分页状态
const opened = ref(false)
const name = ref('')
const keyword = ref('')
const searchedKeyword = ref('') // 记录已提交的关键词，供翻页复用
const users = ref([])
const selected = ref([])
const page = ref(1)
const total = ref(0)

// 请求与提示状态
const busy = ref(false)
const error = ref('')
const notice = ref('')

// 计算属性
const pages = computed(() => Math.max(1, Math.ceil(total.value / 10)))
const locked = computed(() => busy.value || props.disabled)

// 登录失效交给账号组件处理，其他错误在表单内显示
function showError(failure) {
  if (failure.status === 401) emit('session-expired')
  else if (failure.code === 'PLATFORM_ADMIN_REQUIRED') {
    opened.value = false
    emit('permission-denied')
  } else error.value = failure.message || '连接失败，请稍后重试。'
}

/**
 * 查询候选用户。targetPage为目标页码，query为本次使用的关键词。
 * 翻页沿用已提交的搜索条件，已选管理员独立保存。
 */
async function loadUsers(targetPage = 1, query = keyword.value.trim()) {
  if (locked.value) return
  busy.value = true
  emit('busy', true)
  error.value = ''

  try {
    const result = await searchUsers(query, targetPage)
    users.value = result.items
    total.value = result.total
    page.value = result.page
    searchedKeyword.value = query
  } catch (failure) {
    showError(failure)
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 首次展开时加载候选用户，关闭表单保留未提交内容
function toggleOpen() {
  opened.value = !opened.value
  if (opened.value) loadUsers()
}

// 按用户编号添加或移除管理员，避免同一人重复出现
function toggleUser(user) {
  if (selected.value.some(item => item.id === user.id)) {
    selected.value = selected.value.filter(item => item.id !== user.id)
  } else selected.value.push(user)
}

// 检查必填项后提交会议，成功后清空表单并显示会议编号
async function submit() {
  if (locked.value) return
  error.value = ''
  notice.value = ''

  const title = name.value.trim()
  if (!title || [...title].length > 200) {
    error.value = '请填写1～200个字符的会议名称。'
    return
  }
  if (!selected.value.length) {
    error.value = '请至少选择一位会议管理员。'
    return
  }

  busy.value = true
  emit('busy', true)
  try {
    const result = await createConference(title, selected.value.map(user => user.id))
    notice.value = `会议“${title}”创建成功，会议编号：${result.id}。`
    name.value = ''
    selected.value = []
    emit('created')
  } catch (failure) {
    showError(failure)
  } finally {
    busy.value = false
    emit('busy', false)
  }
}
</script>

<template>
  <section class="conference-creator" aria-label="创建会议" :aria-busy="busy">
    <!-- 折叠标题栏 -->
    <div class="profile-heading">
      <div>
        <h2>创建会议</h2>
      </div>
      <button type="button" :disabled="locked" @click="toggleOpen">
        {{ opened ? '收起表单' : '创建会议' }}
      </button>
    </div>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <div v-if="opened">
      <!-- 会议名称与已选管理员 -->
      <p v-if="error" class="form-error" role="alert">{{ error }}</p>
      <label for="conference-name">会议名称</label>
      <input id="conference-name" v-model="name" :disabled="locked" placeholder="请输入会议名称" />

      <h3>会议管理员 <span class="form-hint">已选择 {{ selected.length }} 人</span></h3>
      <p class="form-hint">至少选择一人，可按姓名或邮箱搜索已注册用户。</p>
      <ul v-if="selected.length" class="selected-admins" aria-label="已选管理员">
        <li v-for="user in selected" :key="user.id">
          <span>{{ user.name || '未填写姓名' }} · {{ user.email }}</span>
          <button
            type="button"
            class="secondary"
            :disabled="locked"
            :aria-label="`移除 ${user.email}`"
            @click="toggleUser(user)"
          >
            移除
          </button>
        </li>
      </ul>

      <!-- 候选用户搜索与列表 -->
      <form class="user-search" @submit.prevent="loadUsers()">
        <label for="admin-search">搜索用户</label>
        <div class="search-controls">
          <input id="admin-search" v-model="keyword" :disabled="locked" placeholder="姓名或邮箱" />
          <button :disabled="locked">搜索</button>
        </div>
      </form>

      <p v-if="busy" class="form-hint" role="status">正在处理，请稍候…</p>
      <ul v-else-if="users.length" class="candidate-list" aria-label="候选管理员">
        <li v-for="user in users" :key="user.id">
          <label>
            <input
              type="checkbox"
              :checked="selected.some(item => item.id === user.id)"
              :disabled="locked"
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

      <!-- 分页与提交按钮 -->
      <div class="pagination" aria-label="用户分页">
        <span>共 {{ total }} 人 · 第 {{ page }} / {{ pages }} 页</span>
        <button
          type="button"
          class="secondary"
          :disabled="locked || page <= 1"
          @click="loadUsers(page - 1, searchedKeyword)"
        >
          上一页
        </button>
        <button
          type="button"
          class="secondary"
          :disabled="locked || page >= pages"
          @click="loadUsers(page + 1, searchedKeyword)"
        >
          下一页
        </button>
      </div>
      <div class="actions">
        <button type="button" :disabled="locked" @click="submit">确认创建</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.conference-creator { margin-top: 32px; padding-top: 28px; border-top: 1px solid #e3e3e3; }
h3 { margin: 26px 0 0; font-size: 16px; }
.user-search { max-width: none; }
.search-controls, .pagination { display: flex; align-items: center; gap: 10px; }
.search-controls input { min-width: 0; }
.candidate-list, .selected-admins { list-style: none; padding: 0; margin: 16px 0; }
.candidate-list li { border-bottom: 1px solid #e9e9e9; }
.candidate-list label { display: flex; align-items: center; gap: 12px; padding: 12px 0; margin: 0; cursor: pointer; }
.candidate-list input { width: 18px; height: 18px; flex-shrink: 0; accent-color: #476f80; }
.candidate-list span { min-width: 0; overflow-wrap: anywhere; }
.candidate-list small { display: block; margin-top: 5px; color: #73787b; }
.selected-admins li { display: flex; gap: 12px; align-items: center; justify-content: space-between; background: #fffefc; padding: 10px; margin-bottom: 8px; border-radius: 3px; }
.selected-admins span { overflow-wrap: anywhere; min-width: 0; font-size: 14px; }
.pagination { flex-wrap: wrap; font-size: 13px; }
.pagination span { margin-right: auto; }
@media (max-width: 540px) { .pagination span { width: 100%; } }
</style>
