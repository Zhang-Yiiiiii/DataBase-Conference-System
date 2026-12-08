<script setup>
import { ref } from 'vue'
import { uploadPaperFile } from '../../api/papers.js'
import { uploadFinalFile } from '../../api/finals.js'

// 组件属性与事件
const props = defineProps({
  conferenceId: { type: String, required: true },
  paperId: { type: String, default: null },
  body: { type: Object, default: null },
  attachments: { type: Array, required: true },
  disabled: Boolean,
  finalMode: Boolean, // 为 true 时走定稿上传接口
})

const emit = defineEmits(['update:body', 'update:attachments', 'busy', 'session-expired'])

// 上传状态与提示
const busy = ref(false)
const error = ref('')
const notice = ref('')

/** 单次上传一个文件，成功后更新表单选择；已有文件在论文保存成功前保持不变。 */
async function upload(event, purpose) {
  const input = event.target
  const file = input.files?.[0]
  if (!file || busy.value || props.disabled) return

  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''

  try {
    const limit = purpose === 'body' ? 20 : 10 // 正文最大 20MB，补充材料最大 10MB
    if (file.size > limit * 1024 * 1024) throw new Error(`文件不能超过${limit}MB。`)
    if (purpose === 'attachment' && props.attachments.length >= 5) throw new Error('最多添加5份补充材料。')

    const uploaded = props.finalMode
      ? await uploadFinalFile(props.paperId, purpose, file)
      : await uploadPaperFile(props.conferenceId, purpose, file, props.paperId)

    if (purpose === 'body') {
      emit('update:body', uploaded)
    } else {
      emit('update:attachments', [...props.attachments, uploaded])
    }
    notice.value = props.finalMode ? '文件已上传，正式提交定稿后生效。' : '文件已上传，保存论文后生效。'
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '上传失败，请重试。'
  } finally {
    input.value = '' // 清空文件框以便重复选择同名文件
    busy.value = false
    emit('busy', false)
  }
}

// 判断附件是否支持浏览器直接预览
function previewable(file) {
  return ['pdf', 'png', 'jpg', 'jpeg'].includes(file.file_type)
}
</script>

<template>
  <fieldset :disabled="busy || disabled" aria-label="论文文件" :aria-busy="busy">
    <legend>正文与补充材料</legend>

    <!-- 上传错误与成功提示 -->
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-hint" role="status">{{ notice }}</p>

    <!-- 正文 PDF 上传与预览 -->
    <label :for="finalMode ? 'final-body-upload' : 'paper-body-upload'">
      正文PDF（最大20MB，{{ finalMode ? '正式提交时必填' : '可先登记后补交' }}）
    </label>
    <input
      :id="finalMode ? 'final-body-upload' : 'paper-body-upload'"
      type="file"
      accept=".pdf,application/pdf"
      @change="upload($event, 'body')"
    />

    <div v-if="body" class="file-entry">
      <span>{{ body.original_name }}（{{ (body.size_bytes / 1024).toFixed(1) }} KB）</span>
      <a :href="`/api/files/${body.id}/content`" target="_blank" rel="noopener">预览正文</a>
      <a :href="`/api/files/${body.id}/content?disposition=attachment`" target="_blank" rel="noopener">下载</a>
      <button type="button" class="secondary" @click="emit('update:body', null)">移除正文</button>
    </div>

    <!-- 补充材料上传与列表 -->
    <label :for="finalMode ? 'final-attachment-upload' : 'paper-attachment-upload'">
      补充材料（最多5份，每份最大10MB）
    </label>
    <input
      :id="finalMode ? 'final-attachment-upload' : 'paper-attachment-upload'"
      type="file"
      accept=".pdf,.doc,.docx,.png,.jpg,.jpeg,.zip"
      :disabled="attachments.length >= 5"
      @change="upload($event, 'attachment')"
    />
    <p class="form-hint">支持PDF、Word、PNG/JPEG图片和ZIP。</p>

    <ul>
      <li v-for="file in attachments" :key="file.id" class="file-entry">
        <span>{{ file.original_name }}（{{ (file.size_bytes / 1024).toFixed(1) }} KB）</span>
        <a v-if="previewable(file)" :href="`/api/files/${file.id}/content`" target="_blank" rel="noopener">预览</a>
        <a :href="`/api/files/${file.id}/content?disposition=attachment`" target="_blank" rel="noopener">下载</a>
        <button
          type="button"
          class="secondary"
          @click="emit('update:attachments', attachments.filter(item => item.id !== file.id))"
        >
          移除
        </button>
      </li>
    </ul>
  </fieldset>
</template>

<style scoped>
fieldset { min-width: 0; border: 1px solid #e3e3e3; border-radius: 3px; margin: 18px 0; padding: 16px; }
legend { font-weight: 600; }
.file-entry { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; margin: 12px 0; overflow-wrap: anywhere; }
ul { list-style: none; padding: 0; }
a { color: #476f80; }
</style>
