<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { request, requestWithMetadata, setCsrfToken } from '../../api/client'
import PasswordPanel from './PasswordPanel.vue'
import eyeIcon from '../../assets/icons/eye.svg'
import eyeOffIcon from '../../assets/icons/eye-off.svg'
import ProfileEditor from '../users/ProfileEditor.vue'
import MyPapers from '../papers/MyPapers.vue'
import MyRegistrations from '../registrations/MyRegistrations.vue'
import PlatformConferences from '../conferences/PlatformConferences.vue'
import ConferenceCreator from '../conferences/ConferenceCreator.vue'
import ManagedConferenceList from '../conferences/ManagedConferenceList.vue'
import MyGuestConferences from '../conferences/MyGuestConferences.vue'
import MyReviewerConferences from '../conferences/MyReviewerConferences.vue'
import ReviewWorkspace from '../reviews/ReviewWorkspace.vue'
import { navigate } from '../../navigation.js'

// 组件属性与事件
const props = defineProps({
  page: String,
  conferenceId: String,
  publicPage: Boolean,
})
const emit = defineEmits(['session', 'busy', 'unread'])

// 保存登录状态、已加载的个人资料及其版本
const session = ref(null)
const conferenceRefreshKey = ref(0) // 用于通知管理列表刷新会议数据
const profile = ref(null)
const profileEtag = ref('')
const loading = ref(true)
const error = ref('')
const notice = ref('')

// 同步会话状态与全局加载状态给父组件
watch(session, value => emit('session', value), { deep: true })
watch(loading, value => emit('busy', value))

// 登录与首次改密表单字段
const email = ref('')
const password = ref('')
const showPassword = ref(false)
const currentPassword = ref('')
const newPassword = ref('')
const confirmation = ref('')

// 密码被清空时恢复隐藏，下一次输入默认不显示。
watch(password, value => {
  if (!value) showPassword.value = false
})

// 登录、注册和重发表单共用邮箱；不同邮箱分别记录冷却时间
const mode = ref('login')
const cooldowns = ref({})
const now = ref(Date.now())
let clockTimer

// 当前邮箱对应的标准化键与剩余冷却秒数
const emailKey = computed(() => email.value.trim().toLowerCase())
const remaining = computed(() => Math.max(0, Math.ceil(((cooldowns.value[emailKey.value] || 0) - now.value) / 1000)))

// 个人资料展示字段与性别映射表
const profileFields = [
  ['name', '姓名'],
  ['email', '邮箱'],
  ['gender', '性别'],
  ['education', '学历'],
  ['professional_title', '职称'],
  ['phone', '联系电话'],
  ['institution', '工作单位'],
  ['department', '二级单位'],
  ['postal_code', '邮编'],
  ['address', '通讯地址'],
  ['homepage', '个人主页'],
  ['biography', '个人简介'],
]
const genders = { male: '男', female: '女', other: '其他', undisclosed: '不透露' }

// 切换表单，nextMode 为 login、register 或 resend，保留已输入的邮箱
function switchMode(nextMode) {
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

// 根据当前表单申请注册或重发，成功受理后开始倒计时
async function requestInitialPassword() {
  if (loading.value || remaining.value > 0) return
  await run(async () => {
    const path = mode.value === 'register' ? '/auth/register' : '/auth/initial-password/resend'
    const result = await request(path, { method: 'POST', data: { email: email.value } })
    notice.value = result.message
    startCooldown(60)
  })
}

// 清除页面中的登录状态、资料和 CSRF 校验值
function resetSession() {
  mode.value = 'login'
  session.value = null
  profile.value = null
  profileEtag.value = ''
  setCsrfToken('')
  emit('unread', 0)
}

// 读取个人资料，同时保存后端返回的 ETag 版本
async function loadProfile() {
  const result = await requestWithMetadata('/me')
  profile.value = result.data
  profileEtag.value = result.etag || ''
  if (session.value) session.value.name = result.data.name

  // 顺带拉取未读通知数量，失败时不影响个人资料展示
  try {
    emit('unread', (await request('/me/notifications?page=1&page_size=1')).unread_count || 0)
  } catch {}
}

// 进入资料页时重新读取共享资料，显示管理员在其他入口保存的修改。
watch(() => props.page, page => {
  if (page === 'profile' && session.value && !session.value.must_change_password && !loading.value) {
    run(loadProfile)
  }
})

/**
 * 接收编辑组件的 updated 事件，同步资料、版本和提示。
 * result 包含 profile（最新资料）、etag（版本）和 message（操作提示）。
 */
function updateProfile(result) {
  profile.value = result.profile
  profileEtag.value = result.etag
  session.value.name = result.profile.name
  notice.value = result.message
  error.value = ''
}

// 编辑组件发现登录失效时，恢复登录表单并提示用户
function sessionExpired() {
  resetSession()
  notice.value = ''
  error.value = '登录已失效，请重新登录。'
  navigate('login')
}

// 平台权限发生变化时隐藏管理入口，并说明操作失败的原因
function platformPermissionLost() {
  session.value.is_platform_admin = false
  notice.value = ''
  error.value = '当前账号已没有平台管理员权限。'
}

// value 表示编辑器是否正在请求，用来同步禁用父组件的操作
function setEditorBusy(value) {
  loading.value = value
  if (value) notice.value = ''
}

/**
 * 执行异步操作，统一处理加载状态和错误提示。
 * action 是调用方传入的异步函数，如登录、改密或重新加载资料。
 * 错误在此显示到页面，结束后恢复按钮状态。
 */
async function run(action) {
  loading.value = true
  error.value = ''
  notice.value = ''
  try {
    await action()
  } catch (failure) {
    if (mode.value !== 'login' && failure.retryAfter > 0) startCooldown(failure.retryAfter)
    if (failure.status === 401) resetSession()
    error.value = failure.message || '连接失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

// 登录成功后保存 CSRF 值；已完成首次改密的用户继续加载资料
async function login() {
  await run(async () => {
    session.value = await request('/auth/login', {
      method: 'POST',
      data: { email: email.value, password: password.value },
    })
    setCsrfToken(session.value.csrf_token)
    password.value = ''
    if (!session.value.must_change_password) await loadProfile()
    if (props.page === 'login') navigate(session.value.must_change_password ? 'profile' : 'home')
  })
}

// 检查两次新密码是否一致，改密成功后返回登录表单
async function changePassword() {
  if (newPassword.value !== confirmation.value) {
    error.value = '两次输入的新密码不一致'
    return
  }
  await run(async () => {
    await request('/auth/password/initial', {
      method: 'POST',
      data: { current_password: currentPassword.value, new_password: newPassword.value },
    })
    currentPassword.value = ''
    newPassword.value = ''
    confirmation.value = ''
    resetSession()
    notice.value = '密码已修改，请使用新密码登录。'
  })
}

// 请求后端撤销会话，再清空页面中的登录状态和密码
async function logout() {
  await run(async () => {
    await request('/auth/logout', { method: 'POST', data: {} })
    resetSession()
    currentPassword.value = ''
    newPassword.value = ''
    confirmation.value = ''
    notice.value = '已退出登录。'
  })
}

// 页面加载后，通过浏览器已有的 Cookie 恢复登录状态
onMounted(async () => {
  clockTimer = setInterval(() => {
    now.value = Date.now()
  }, 1000)
  try {
    session.value = await request('/auth/session')
    setCsrfToken(session.value.csrf_token)
    if (!session.value.must_change_password) await loadProfile()
  } catch (failure) {
    if (failure.status === 401) resetSession()
    else error.value = '读取登录状态失败，请刷新页面重试。'
  } finally {
    loading.value = false
  }
})

// 组件卸载时停止倒计时，避免定时器继续运行
onUnmounted(() => clearInterval(clockTimer))
</script>

<template>
  <section v-show="!publicPage" class="account-panel" aria-label="账号与个人资料" :aria-busy="loading">
    <!-- 未登录时的密码重置入口与全局提示 -->
    <PasswordPanel
      v-if="!session && ['login', 'profile'].includes(page)"
      :disabled="loading"
      @busy="setEditorBusy"
      @changed="resetSession"
    />
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <!-- 未登录：登录 / 邮箱注册 / 重发初始密码表单 -->
    <form v-if="!session" @submit.prevent="mode === 'login' ? login() : requestInitialPassword()">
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

    <!-- 首次登录：强制修改初始密码表单 -->
    <form v-else-if="session.must_change_password" @submit.prevent="changePassword">
      <h2>设置个人密码</h2>
      <p class="form-hint">首次登录需要修改初始密码，新密码为 6～32 个字符。</p>
      <label for="current-password">当前密码</label>
      <input
        id="current-password"
        v-model="currentPassword"
        type="password"
        autocomplete="current-password"
        required
        minlength="6"
        maxlength="32"
      />
      <label for="new-password">新密码</label>
      <input
        id="new-password"
        v-model="newPassword"
        type="password"
        autocomplete="new-password"
        required
        minlength="6"
        maxlength="32"
      />
      <label for="confirm-password">确认新密码</label>
      <input
        id="confirm-password"
        v-model="confirmation"
        type="password"
        autocomplete="new-password"
        required
        minlength="6"
        maxlength="32"
      />
      <div class="actions">
        <button :disabled="loading">确认修改</button>
        <button type="button" class="secondary" :disabled="loading" @click="logout">退出登录</button>
      </div>
    </form>

    <!-- 已登录：按当前路由渲染对应功能模块 -->
    <div v-else>
      <p v-if="page === 'platform' && !session.is_platform_admin" role="alert">当前账号没有平台管理权限。</p>

      <!-- 个人资料展示与编辑 -->
      <template v-if="page === 'profile' || page === 'login'">
        <div class="profile-heading">
          <h2>我的个人资料</h2>
          <button class="secondary" :disabled="loading" @click="logout">退出登录</button>
        </div>
        <dl v-if="profile" class="profile-fields">
          <div v-if="profile.photo_file_id">
            <dt>个人照片</dt>
            <dd>
              <img
                :src="`/api/files/${profile.photo_file_id}/content`"
                alt="个人照片"
                width="120"
                height="120"
                style="object-fit: contain; border-radius: 8px"
              />
            </dd>
          </div>
          <div v-for="[key, label] in profileFields" :key="key">
            <dt>{{ label }}</dt>
            <dd>{{ (key === 'gender' ? genders[profile[key]] : profile[key]) || '未填写' }}</dd>
          </div>
        </dl>
        <button v-else :disabled="loading" @click="run(loadProfile)">重新加载资料</button>
        <ProfileEditor
          v-if="profile"
          :profile="profile"
          :etag="profileEtag"
          :disabled="loading"
          @updated="updateProfile"
          @session-expired="sessionExpired"
          @busy="setEditorBusy"
        >
          <template #account-actions>
            <PasswordPanel signed-in inline :disabled="loading" @busy="setEditorBusy" @changed="resetSession" />
          </template>
        </ProfileEditor>
      </template>

      <!-- 投稿、参会报名、审稿与消息工作区 -->
      <MyPapers
        v-if="profile && page === 'papers'"
        :conference-id="conferenceId"
        :key="`${session.user_id}-${conferenceId}`"
        :profile="profile"
        :disabled="loading"
        @session-expired="sessionExpired"
        @busy="setEditorBusy"
      />
      <MyRegistrations
        v-if="profile && page === 'registrations'"
        :conference-id="conferenceId"
        :key="`${session.user_id}-${conferenceId}`"
        :profile="profile"
        :disabled="loading"
        @session-expired="sessionExpired"
        @busy="setEditorBusy"
      />
      <p v-if="page === 'reviews'" class="workspace-links">
        <a href="#reviewer-profile">修改审稿容量与关键词</a> · <a href="#guest">嘉宾会议</a>
      </p>
      <ReviewWorkspace
        v-if="['reviews', 'messages'].includes(page)"
        :key="`${session.user_id}-${page}-${conferenceId}`"
        :conference-id="conferenceId"
        :messages-only="page === 'messages'"
        :disabled="loading"
        @busy="setEditorBusy"
        @session-expired="sessionExpired"
        @unread="emit('unread', $event)"
      />
      <MyGuestConferences
        v-if="['guest', 'profile'].includes(page)"
        :conference-id="page === 'guest' ? conferenceId : ''"
        :key="`${session.user_id}-${conferenceId}`"
        :disabled="loading"
        @busy="setEditorBusy"
        @session-expired="sessionExpired"
      />
      <MyReviewerConferences
        v-if="page === 'reviewer-profile'"
        :key="session.user_id"
        :disabled="loading"
        @session-expired="sessionExpired"
        @busy="setEditorBusy"
      />

      <!-- 平台管理与会议管理入口 -->
      <PlatformConferences
        v-if="session.is_platform_admin && page === 'platform'"
        :disabled="loading"
        @busy="setEditorBusy"
        @session-expired="sessionExpired"
        @updated="conferenceRefreshKey++"
      />
      <ConferenceCreator
        v-if="session.is_platform_admin && page === 'platform'"
        :disabled="loading"
        @session-expired="sessionExpired"
        @busy="setEditorBusy"
        @permission-denied="platformPermissionLost"
        @created="conferenceRefreshKey++"
      />
      <ManagedConferenceList
        v-if="page === 'manage'"
        :key="`${session.user_id}-${conferenceId}`"
        :conference-id="conferenceId"
        :disabled="loading"
        :refresh-key="conferenceRefreshKey"
        @session-expired="sessionExpired"
        @busy="setEditorBusy"
      />
    </div>
  </section>
</template>

<style scoped>
.password-field { position: relative; }
.password-field input { padding-right: 48px; }
.password-toggle { position: absolute; right: 4px; top: 50%; transform: translateY(-50%); display: inline-flex; align-items: center; justify-content: center; width: 36px; height: 34px; padding: 7px; border: 0; background: transparent; }
.password-toggle:hover { background: #f3f4f4; }
.password-toggle img { opacity: .65; }
.password-toggle:hover img { opacity: 1; }
</style>
