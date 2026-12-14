<script setup>
import { computed, onUnmounted, ref, watch } from 'vue'
import { request } from '../../api/client.js'
import eyeIcon from '../../assets/icons/eye.svg'
import eyeOffIcon from '../../assets/icons/eye-off.svg'

const props = defineProps({ loading: Boolean })
const emit = defineEmits(['busy', 'login', 'clear'])
const error = ref('')
const notice = ref('')

const email = ref('')
const password = ref('')
const showPassword = ref(false)

// 密码被清空时恢复隐藏，下一次输入默认不显示。
watch(password, value => {
  if (!value) showPassword.value = false
})

// 登录、注册和重发表单共用邮箱；不同邮箱分别记录冷却时间
const mode = ref('login')
const cooldowns = ref({})
const now = ref(Date.now())
const clockTimer = setInterval(() => { now.value = Date.now() }, 1000)
onUnmounted(() => clearInterval(clockTimer))

// 当前邮箱对应的标准化键与剩余冷却秒数
const emailKey = computed(() => email.value.trim().toLowerCase())
const remaining = computed(() => Math.max(0, Math.ceil(((cooldowns.value[emailKey.value] || 0) - now.value) / 1000)))

// 切换表单，nextMode 为 login、register 或 resend，保留已输入的邮箱
function switchMode(nextMode) {
  emit('clear')
  mode.value = nextMode
  password.value = ''
  error.value = ''
  notice.value = ''
}

// 为当前邮箱设置倒计时，seconds 为等待秒数
function startCooldown(seconds) {
  now.value = Date.now()
  cooldowns.value[emailKey.value] = now.value + seconds * 1000
}

// 登录成功后由账号页接管会话，注册和重发只显示受理结果。
async function submit() {
  if (props.loading || (mode.value !== 'login' && remaining.value > 0)) return
  emit('clear')
  emit('busy', true)
  error.value = ''
  notice.value = ''
  let session
  try {
    const data = { email: email.value }
    if (mode.value === 'login') {
      data.password = password.value
      session = await request('/auth/login', { method: 'POST', data })
    } else {
      const path = mode.value === 'register' ? '/auth/register' : '/auth/initial-password/resend'
      const result = await request(path, { method: 'POST', data })
      notice.value = result.message
      startCooldown(60)
    }
  } catch (failure) {
    if (mode.value !== 'login' && failure.retryAfter > 0) startCooldown(failure.retryAfter)
    error.value = failure.message || '连接失败，请稍后重试'
  } finally {
    emit('busy', false)
  }
  if (session) emit('login', session)
}
</script>

<template>
  <form @submit.prevent="submit">
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>
    <h2>{{ mode === 'login' ? '登录账号' : mode === 'register' ? '邮箱注册' : '重发初始密码' }}</h2>
    <p v-if="mode === 'register'" class="form-hint">系统将向邮箱发送初始密码，首次登录后设置个人密码。</p>
    <p v-if="mode === 'resend'" class="form-hint">仅用于尚未设置个人密码的账号。重发后，旧初始密码失效。</p>
    <label for="email">邮箱</label>
    <input
      id="email"
      v-model="email"
      type="email"
      autocomplete="username"
      required
      maxlength="254"
      :disabled="loading"
    />

    <template v-if="mode === 'login'">
      <label for="password">密码</label>
      <div class="password-field">
        <input
          id="password"
          v-model="password"
          :type="showPassword ? 'text' : 'password'"
          autocomplete="current-password"
          required
          minlength="6"
          maxlength="32"
          :disabled="loading"
        />
        <button
          type="button"
          class="password-toggle"
          :aria-label="showPassword ? '隐藏密码' : '显示密码'"
          :title="showPassword ? '隐藏密码' : '显示密码'"
          :aria-pressed="showPassword"
          aria-controls="password"
          :disabled="loading"
          @click="showPassword = !showPassword"
        >
          <img :src="showPassword ? eyeOffIcon : eyeIcon" alt="" aria-hidden="true" width="20" height="20" />
        </button>
      </div>
      <button :disabled="loading">{{ loading ? '请稍候…' : '登录' }}</button>
    </template>

    <template v-else>
      <p v-if="remaining > 0" class="form-hint">请在 {{ remaining }} 秒后再次申请。</p>
      <button :disabled="loading || remaining > 0">{{ loading ? '请稍候…' : mode === 'register' ? '注册并获取初始密码' : '申请重发' }}</button>
    </template>

    <div class="actions">
      <button v-if="mode !== 'login'" type="button" class="secondary" :disabled="loading" @click="switchMode('login')">返回登录</button>
      <button v-if="mode !== 'register'" type="button" class="secondary" :disabled="loading" @click="switchMode('register')">邮箱注册</button>
      <button v-if="mode !== 'resend'" type="button" class="secondary" :disabled="loading" @click="switchMode('resend')">重发初始密码</button>
    </div>
  </form>
</template>

<style scoped>
.password-field { position: relative; }
.password-field input { padding-right: 48px; }
.password-toggle { position: absolute; right: 4px; top: 50%; transform: translateY(-50%); display: inline-flex; align-items: center; justify-content: center; width: 36px; height: 34px; padding: 7px; border: 0; background: transparent; }
.password-toggle:hover { background: #f3f4f4; }
.password-toggle img { opacity: .65; }
.password-toggle:hover img { opacity: 1; }
</style>
