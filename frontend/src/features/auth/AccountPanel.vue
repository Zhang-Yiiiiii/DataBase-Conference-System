<script setup>
import { onMounted, ref, watch } from 'vue'
import { request, requestWithMetadata, setCsrfToken } from '../../api/client'
import PasswordPanel from './PasswordPanel.vue'
import LoginForm from './LoginForm.vue'
import ProfileEditor from '../users/ProfileEditor.vue'
import Workspace from '../Workspace.vue'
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
const profile = ref(null)
const profileEtag = ref('')
const loading = ref(true)
const error = ref('')
const notice = ref('')

// 同步会话状态与全局加载状态给父组件
watch(session, value => emit('session', value), { deep: true })
watch(loading, value => emit('busy', value))

const currentPassword = ref('')
const newPassword = ref('')
const confirmation = ref('')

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

// 清除页面中的登录状态、资料和 CSRF 校验值
function resetSession() {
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
 * action 是调用方传入的异步函数，如更新会话、改密或重新加载资料。
 * 错误在此显示到页面，结束后恢复按钮状态。
 */
async function run(action) {
  loading.value = true
  error.value = ''
  notice.value = ''
  try {
    await action()
  } catch (failure) {
    if (failure.status === 401) resetSession()
    error.value = failure.message || '连接失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

// 登录成功后保存 CSRF 值；已完成首次改密的用户继续加载资料
async function login(result) {
  await run(async () => {
    session.value = result
    setCsrfToken(result.csrf_token)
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

    <LoginForm
      v-if="!session"
      :loading="loading"
      @busy="setEditorBusy"
      @clear="error = ''; notice = ''"
      @login="login"
    />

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

      <Workspace
        :key="`${session.user_id}-${page}-${conferenceId}`"
        :page="page"
        :session="session"
        :profile="profile"
        :conference-id="conferenceId"
        :disabled="loading"
        @busy="setEditorBusy"
        @session-expired="sessionExpired"
        @permission-denied="platformPermissionLost"
        @unread="emit('unread', $event)"
      />
    </div>
  </section>
</template>
