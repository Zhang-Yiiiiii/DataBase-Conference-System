<script setup>
import UserSelector from './UserSelector.vue'
import { computed, ref } from 'vue'
import { createConference } from '../../api/conferences'

// 组件属性与事件
const props = defineProps({ disabled: Boolean })
const emit = defineEmits(['session-expired', 'permission-denied', 'busy', 'created'])

// 会议名称与已选管理员
const opened = ref(false)
const name = ref('')
const selected = ref([])
// 请求与提示状态
const busy = ref(false)
const error = ref('')
const notice = ref('')

// 计算属性
const locked = computed(() => busy.value || props.disabled)

// 登录失效交给账号组件处理，其他错误在表单内显示
function showError(failure) {
  if (failure.status === 401) emit('session-expired')
  else if (failure.code === 'PLATFORM_ADMIN_REQUIRED') {
    opened.value = false
    emit('permission-denied')
  } else error.value = failure.message || '连接失败，请稍后重试。'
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
      <button type="button" :disabled="locked" @click="opened = !opened">
        {{ opened ? '收起表单' : '创建会议' }}
      </button>
    </div>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <div v-if="opened">
      <!-- 会议名称与已选管理员 -->
      <p v-if="error" class="form-error" role="alert">{{ error }}</p>
      <label for="conference-name">会议名称</label>
      <input id="conference-name" v-model="name" :disabled="locked" placeholder="请输入会议名称" />

      <UserSelector
        v-model="selected"
        :disabled="locked"
        @busy="emit('busy', $event)"
        @session-expired="emit('session-expired')"
        @permission-denied="emit('permission-denied')"
      />
      <div class="actions">
        <button type="button" :disabled="locked" @click="submit">确认创建</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.conference-creator { margin-top: 32px; padding-top: 28px; border-top: 1px solid #e3e3e3; }
</style>
