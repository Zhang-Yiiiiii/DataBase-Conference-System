<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { onMounted, ref } from 'vue'
import { request, requestWithMetadata } from '../../api/client.js'

// 组件属性与事件
const props = defineProps({
  conferenceId: { type: String, required: true },
  expertId: { type: String, required: true },
})
const emit = defineEmits(['close', 'updated', 'busy', 'session-expired'])

// 专家资料与表单状态
const profile = ref(null)
const form = ref(null)
const etag = ref('') // 乐观锁版本标记
const busy = ref(false)
const error = ref('')
const notice = ref('')

// 文本输入字段定义：[字段名, 显示标签, 最大长度]
const fields = [
  ['name', '姓名', 100],
  ['institution', '工作单位', 200],
  ['department', '二级单位', 200],
  ['address', '通讯地址', 500],
  ['postal_code', '邮编', 20],
  ['homepage', '个人主页', 2048],
]
const base = `/manage/conferences/${props.conferenceId}/experts/${props.expertId}`

/** 资料和照片共用忙碌状态；读取失败可重试，保存失败保留已填写内容。 */
async function run(action = 'load', file = null) {
  if (busy.value) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''

  try {
    // 上传照片仅更新表单中的文件编号，保存资料后生效
    if (action === 'upload') {
      if (!file) return
      const data = new FormData()
      data.append('file', file)
      form.value.photo_file_id = (await request(`${base}/photo`, { method: 'POST', data })).id
      notice.value = '照片已上传，保存资料后生效。'
      return
    }

    const options = action === 'save'
      ? { method: 'PUT', data: form.value, headers: { 'If-Match': etag.value } }
      : {}
    const result = await requestWithMetadata(base, options)
    profile.value = result.data
    etag.value = result.etag
    form.value = Object.fromEntries(
      [...fields.map(([key]) => key), 'gender', 'biography', 'photo_file_id'].map(key => [key, result.data[key]])
    )

    if (action === 'save') {
      notice.value = '专家资料已保存。'
      emit('updated', result.data)
      window.dispatchEvent(new Event('conference-publication-changed'))
    }
  } catch (failure) {
    error.value = failure.message
    if (failure.status === 401) emit('session-expired')
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

onMounted(() => run())
</script>

<template>
  <section aria-label="专家个人资料">
    <!-- 标题栏与提示信息 -->
    <div class="refresh-heading">
      <h4>编辑专家个人资料</h4>
      <RefreshButton label="重新加载资料" :busy="busy" :disabled="busy" @click="run()" />
    </div>
    <p class="form-hint">修改将同步到该专家的个人资料及其他会议。</p>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>
    <div class="actions">
      <button class="secondary" :disabled="busy" @click="emit('close')">关闭编辑</button>
    </div>

    <!-- 专家个人资料表单 -->
    <form v-if="form" @submit.prevent="run('save')">
      <fieldset :disabled="busy">
        <p>账号邮箱：{{ profile.email }}</p>
        <label v-for="[key,label,max] in fields" :key="key">
          {{ label }}
          <input
            v-model="form[key]"
            :maxlength="max"
            :required="key === 'name'"
            :type="key === 'homepage' ? 'url' : 'text'"
          >
        </label>

        <label>
          性别
          <select v-model="form.gender">
            <option :value="null">未填写</option>
            <option value="male">男</option>
            <option value="female">女</option>
            <option value="other">其他</option>
            <option value="undisclosed">不公开</option>
          </select>
        </label>

        <label>
          个人简介
          <textarea v-model="form.biography" maxlength="5000" />
        </label>

        <!-- 专家照片上传与预览 -->
        <label>
          专家照片（JPEG、PNG，最多2MB）
          <input type="file" accept=".jpg,.jpeg,.png" @change="run('upload', $event.target.files[0])">
        </label>
        <div v-if="form.photo_file_id">
          <img :src="`/api/files/${form.photo_file_id}/content`" alt="专家照片" width="100" height="100">
          <button type="button" class="secondary" @click="form.photo_file_id = null">移除照片</button>
        </div>

        <button type="submit">保存专家资料</button>
      </fieldset>
    </form>
  </section>
</template>

<style scoped>
section { margin:20px 0; padding:20px 0; border-top:1px solid #ddd; }
fieldset { border:0; padding:0; display:grid; gap:12px; } label { display:grid; gap:6px; } img { object-fit:contain; } textarea { min-height:100px; }
</style>
