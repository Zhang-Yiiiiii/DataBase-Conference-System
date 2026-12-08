<script setup>
import { ref, watch } from 'vue'
import { requestWithMetadata } from '../../api/client'
import { uploadProfilePhoto } from '../../api/files'

// 父组件传入最新资料、版本和禁用状态
const props = defineProps({
  profile: { type: Object, required: true },
  etag: { type: String, default: '' },
  disabled: { type: Boolean, default: false },
})

// 向父组件报告资料更新、登录失效和请求忙碌状态
const emit = defineEmits(['updated', 'session-expired', 'busy'])

// 编辑开关与表单副本（取消编辑时可恢复父组件中的资料）
const editing = ref(false)
const name = ref('')
const phone = ref('')
const gender = ref('')
const education = ref('')
const professionalTitle = ref('')
const institution = ref('')
const department = ref('')
const postalCode = ref('')
const address = ref('')
const homepage = ref('')
const biography = ref('')

// 照片文件编号、请求状态与版本冲突提示
const photoFileId = ref(null)
const photoNotice = ref('')
const busy = ref(false)
const error = ref('')
const conflict = ref(false)

// 将父组件提供的资料填入表单，并清除上次错误和版本冲突提示
function resetFields() {
  name.value = props.profile.name || ''
  phone.value = props.profile.phone || ''
  gender.value = props.profile.gender || ''
  education.value = props.profile.education || ''
  professionalTitle.value = props.profile.professional_title || ''
  institution.value = props.profile.institution || ''
  department.value = props.profile.department || ''
  postalCode.value = props.profile.postal_code || ''
  address.value = props.profile.address || ''
  homepage.value = props.profile.homepage || ''
  biography.value = props.profile.biography || ''
  photoFileId.value = props.profile.photo_file_id
  photoNotice.value = ''
  error.value = ''
  conflict.value = false
}

// 首次打开及父组件更新资料后，同步表单内容
watch(() => props.profile, resetFields, { immediate: true })

// 用当前资料打开编辑表单
function startEditing() {
  resetFields()
  editing.value = true
}

// 放弃尚未保存的输入并关闭编辑表单
function cancelEditing() {
  resetFields()
  editing.value = false
}

/** 上传图片后只更新表单编号，点击保存资料才替换原照片；上传失败保留原选择。 */
async function uploadPhoto(event) {
  const input = event.target
  const file = input.files?.[0]
  if (!file || busy.value || props.disabled) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  photoNotice.value = ''
  try {
    if (file.size > 2 * 1024 * 1024) throw new Error('照片大小不能超过2MB。')
    const uploaded = await uploadProfilePhoto(file)
    photoFileId.value = uploaded.id
    photoNotice.value = '照片已上传，保存资料后生效。'
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '上传失败，请重试。'
  } finally {
    input.value = '' // 清空文件输入，方便重新选择同名文件
    busy.value = false
    emit('busy', false)
  }
}

/**
 * 保存资料，或在版本冲突后重新加载资料。
 * @param {boolean} reload true 表示读取最新资料，false 表示保存本次输入
 * 成功后通过 updated 事件交给父组件更新资料和版本。
 */
async function submit(reload = false) {
  if (busy.value) return
  error.value = ''
  if (!reload && (!name.value.trim() || !phone.value.trim())) {
    error.value = '姓名和联系电话不能为空。'
    return
  }
  if (!reload && !props.etag) {
    error.value = '读取资料失败，请先加载最新资料。'
    conflict.value = true
    return
  }
  busy.value = true
  emit('busy', true)
  try {
    const result = await requestWithMetadata('/me', reload ? {} : {
      method: 'PUT',
      // 把读取时的版本交给后端检查，避免覆盖其他页面的修改
      headers: { 'If-Match': props.etag },
      data: {
        name: name.value,
        phone: phone.value,
        gender: gender.value || null,
        education: education.value.trim() || null,
        professional_title: professionalTitle.value.trim() || null,
        institution: institution.value.trim() || null,
        department: department.value.trim() || null,
        postal_code: postalCode.value.trim() || null,
        address: address.value.trim() || null,
        homepage: homepage.value.trim() || null,
        biography: biography.value.trim() || null,
        photo_file_id: photoFileId.value,
      },
    })
    if (!result.etag) throw new Error('未能读取最新资料，请重新加载。')
    // 保存和重新加载都需要同步新的资料版本
    emit('updated', {
      profile: result.data,
      etag: result.etag,
      message: reload ? '已加载最新资料，请确认后重新修改。' : '个人资料已保存。',
    })
    editing.value = reload
    conflict.value = false
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    // 发生冲突时保留输入，由用户决定何时加载最新资料
    if (failure.code === 'PROFILE_CONFLICT') {
      conflict.value = true
      error.value = '个人资料已在其他页面修改，本次输入尚未保存。请加载最新资料后重新修改。'
    } else {
      error.value = failure.message || '保存失败，请稍后重试。'
    }
  } finally {
    busy.value = false
    emit('busy', false)
  }
}
</script>

<template>
  <div class="profile-editor">
    <!-- 未进入编辑态时的操作栏 -->
    <div v-if="!editing" class="actions">
      <button type="button" :disabled="disabled" @click="startEditing">编辑个人资料</button>
      <slot name="account-actions" />
    </div>

    <!-- 个人资料编辑表单 -->
    <form v-else aria-label="编辑个人资料" :aria-busy="busy" @submit.prevent="submit()">
      <h3>编辑个人资料</h3>
      <p v-if="error" class="form-error" role="alert">{{ error }}</p>

      <!-- 个人照片上传与预览 -->
      <label for="profile-photo">个人照片（选填）</label>
      <input
        id="profile-photo"
        type="file"
        accept="image/png,image/jpeg"
        :disabled="busy || disabled || conflict"
        @change="uploadPhoto"
      />
      <p class="form-hint">支持PNG、JPEG，最大2MB，尺寸不超过4096×4096。</p>
      <p v-if="photoNotice" class="form-hint" role="status">{{ photoNotice }}</p>
      <div v-if="photoFileId" class="actions">
        <img class="profile-photo" :src="`/api/files/${photoFileId}/content`" alt="个人照片预览" />
        <button
          type="button"
          class="secondary"
          :disabled="busy || disabled"
          @click="photoFileId = null; photoNotice = '保存资料后移除照片。'"
        >移除照片</button>
      </div>

      <!-- 基本信息字段 -->
      <fieldset class="form-section">
        <legend>基本信息</legend>
        <div class="field-grid profile-grid">
          <div>
            <label for="profile-name">姓名</label>
            <input id="profile-name" v-model="name" autocomplete="name" required maxlength="100" :disabled="busy" />
          </div>
          <div>
            <label for="profile-phone">联系电话</label>
            <input id="profile-phone" v-model="phone" type="tel" autocomplete="tel" required maxlength="32" :disabled="busy" />
          </div>
          <div>
            <label for="profile-gender">性别</label>
            <select id="profile-gender" v-model="gender" :disabled="busy">
              <option value="">未填写</option>
              <option value="male">男</option>
              <option value="female">女</option>
              <option value="other">其他</option>
              <option value="undisclosed">不愿透露</option>
            </select>
          </div>
          <div>
            <label for="profile-education">学历</label>
            <input id="profile-education" v-model="education" maxlength="100" placeholder="例如：本科、硕士、博士" :disabled="busy" />
          </div>
          <div>
            <label for="profile-title">职称</label>
            <input id="profile-title" v-model="professionalTitle" maxlength="100" placeholder="例如：讲师；没有职称可填写无" :disabled="busy" />
          </div>
        </div>
      </fieldset>

      <!-- 单位与联系方式字段 -->
      <fieldset class="form-section">
        <legend>单位与联系方式</legend>
        <div class="field-grid profile-grid">
          <div>
            <label for="profile-institution">工作单位</label>
            <input id="profile-institution" v-model="institution" maxlength="200" autocomplete="organization" placeholder="例如：华南理工大学" :disabled="busy" />
          </div>
          <div>
            <label for="profile-department">二级单位</label>
            <input id="profile-department" v-model="department" maxlength="200" placeholder="例如：计算机科学与工程学院" :disabled="busy" />
          </div>
          <div>
            <label for="profile-postal-code">邮编</label>
            <input id="profile-postal-code" v-model="postalCode" maxlength="20" autocomplete="postal-code" :disabled="busy" />
          </div>
          <div>
            <label for="profile-address">通讯地址</label>
            <input id="profile-address" v-model="address" maxlength="500" autocomplete="street-address" :disabled="busy" />
          </div>
        </div>
      </fieldset>

      <!-- 个人介绍选填字段 -->
      <fieldset class="form-section">
        <legend>个人介绍（选填）</legend>
        <label for="profile-homepage">个人主页</label>
        <input
          id="profile-homepage"
          v-model="homepage"
          inputmode="url"
          autocomplete="url"
          maxlength="2048"
          placeholder="https://example.com"
          aria-describedby="homepage-hint"
          :disabled="busy"
        />
        <p id="homepage-hint" class="form-hint">填写以 http:// 或 https:// 开头的完整网址。</p>
        <label for="profile-biography">个人简介</label>
        <textarea
          id="profile-biography"
          v-model="biography"
          rows="5"
          maxlength="5000"
          aria-describedby="biography-hint"
          :disabled="busy"
        ></textarea>
        <p id="biography-hint" class="form-hint">最多5000个字符，可分行填写。</p>
      </fieldset>

      <!-- 保存、取消与版本冲突恢复按钮 -->
      <div class="actions form-actions">
        <button type="submit" :disabled="busy || disabled || conflict">{{ busy ? '处理中…' : '保存资料' }}</button>
        <button type="button" class="secondary" :disabled="busy" @click="cancelEditing">取消编辑</button>
      </div>
      <template v-if="conflict">
        <p class="form-hint">加载最新资料会替换上面的输入，请先记下需要保留的内容。</p>
        <button type="button" class="secondary" :disabled="busy" @click="submit(true)">加载最新资料</button>
      </template>
    </form>
  </div>
</template>

<style scoped>
.profile-photo { width: 120px; height: 120px; object-fit: contain; border-radius: 3px; }
</style>
