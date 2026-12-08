<script setup>
import { ref } from 'vue'
import { request } from '../../api/client.js'

// 组件属性与事件
const props = defineProps({
  signedIn: Boolean,
  disabled: Boolean,
  inline: Boolean,
})
const emit = defineEmits(['busy', 'changed'])

// 令牌只留在组件内存，立即从地址栏移除，避免后续页面带着链接令牌。
const token = ref(new URLSearchParams(window.location.hash.slice(1)).get('reset_token') || '')
if (token.value) {
  history.replaceState(null, '', window.location.pathname + window.location.search)
}

// 面板展开状态、表单字段与反馈提示
const opened = ref(!!token.value)
const email = ref('')
const current = ref('')
const password = ref('')
const confirm = ref('')
const busy = ref(false)
const error = ref('')
const notice = ref('')

// 提交密码重置申请、邮件令牌重置或已登录改密
async function submit() {
  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''
  try {
    if (token.value || props.signedIn) {
      if (password.value !== confirm.value) throw new Error('两次新密码不一致')
      const path = token.value ? '/auth/password-reset/confirm' : '/auth/password/change'
      const data = token.value
        ? { token: token.value, new_password: password.value }
        : { current_password: current.value, new_password: password.value }
      await request(path, { method: 'POST', data })
      token.value = ''
      current.value = ''
      password.value = ''
      confirm.value = ''
      notice.value = '密码已修改，请使用新密码重新登录。'
      opened.value = false
      emit('changed')
    } else {
      const result = await request('/auth/password-reset/request', {
        method: 'POST',
        data: { email: email.value },
      })
      notice.value = result.message
    }
  } catch (failure) {
    error.value = failure.message
  } finally {
    busy.value = false
    emit('busy', false)
  }
}
</script>

<template>
  <!-- 密码修改与重置面板 -->
  <section class="password-panel" :class="{ 'inline-panel': inline }">
    <button class="secondary" :disabled="busy || disabled" @click="opened = !opened">
      {{ token ? '设置新密码' : signedIn ? '修改密码' : '忘记密码' }}
    </button>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <!-- 展开后的密码表单 -->
    <form v-if="opened" @submit.prevent="submit">
      <fieldset :disabled="busy || disabled">
        <legend>{{ token ? '通过邮件重置密码' : signedIn ? '修改个人密码' : '申请密码重置邮件' }}</legend>
        <template v-if="token || signedIn">
          <label v-if="!token">
            当前密码
            <input v-model="current" type="password" autocomplete="current-password" required minlength="6" maxlength="32">
          </label>
          <label>
            新密码
            <input v-model="password" type="password" autocomplete="new-password" required minlength="6" maxlength="32">
          </label>
          <label>
            确认新密码
            <input v-model="confirm" type="password" autocomplete="new-password" required minlength="6" maxlength="32">
          </label>
        </template>
        <label v-else>
          注册邮箱
          <input v-model="email" type="email" autocomplete="email" required maxlength="254">
        </label>
        <button type="submit">{{ token || signedIn ? '确认修改' : '发送重置邮件' }}</button>
      </fieldset>
    </form>
  </section>
</template>
<style scoped>
.password-panel { margin-bottom:20px; } fieldset { border:0; padding:12px 0; display:grid; gap:12px; } label { display:grid; gap:6px; }
/* 个人资料页中按钮并排，展开的密码表单单独占一行。 */
.inline-panel { display: contents; }
.inline-panel > form, .inline-panel > p { flex-basis: 100%; }
</style>
