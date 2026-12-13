<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { onMounted, ref } from 'vue'
import { listProgram, saveProgram, deleteProgram } from '../../api/program.js'
import { request } from '../../api/client.js'
import { toBeijingInput, fromBeijingInput } from '../conferences/timeline.js'
import { formatPaperDate } from '../papers/form.js'
import { confirmAction } from '../../components/confirmation.js'

// 组件属性与事件
const props = defineProps({ conferenceId: { type: String, required: true } })
const emit = defineEmits(['close', 'busy', 'session-expired'])

// 分类标签、列表与表单状态
const kind = ref('announcements') // announcements | resources | members
const items = ref([])
const form = ref(null)
const original = ref(null) // 正在编辑的原记录，新增时为 null
const busy = ref(false)
const error = ref('')
const message = ref('')
const fileKey = ref(0) // 用于重置文件选择框

// 打开新增或编辑表单，按当前分类初始化字段与时间/职务格式
function edit(item = null) {
  original.value = item
  fileKey.value++
  const defaults = kind.value === 'announcements'
    ? {
        title: '',
        content: '',
        publisher_name: '',
        valid_from: '',
        valid_until: '',
        is_urgent: false,
        pdf_file_id: null,
        is_published: false,
      }
    : kind.value === 'resources'
      ? { title: '', description: '', file_id: null, display_order: 0, is_published: false }
      : { user_id: null, name: '', homepage_url: '', biography: '', display_order: 0, positions: '' }

  form.value = Object.fromEntries(
    Object.keys(defaults).map(key => [key, item ? (item[key] ?? defaults[key]) : defaults[key]]),
  )
  if (kind.value === 'announcements') {
    for (const key of ['valid_from', 'valid_until']) {
      form.value[key] = item?.[key] ? toBeijingInput(item[key]) : ''
    }
  }
  if (kind.value === 'members' && item) {
    form.value.positions = item.positions.join('\n')
  }
}

// action对应加载、保存、删除或上传；失败时保留用户输入。
async function run(action = 'load', item = null) {
  if (busy.value) return
  if (action === 'delete' && !await confirmAction('确认删除这项资料？')) return

  busy.value = true
  emit('busy', true)
  error.value = ''
  message.value = ''
  try {
    if (action === 'save') {
      const data = { ...form.value }
      // 选填文本去空白并归一化为 null
      for (const key of ['content', 'publisher_name', 'description', 'homepage_url', 'biography', 'user_id']) {
        if (key in data) data[key] = data[key]?.trim() || null
      }
      if (kind.value === 'announcements') {
        for (const key of ['valid_from', 'valid_until']) {
          data[key] = data[key] ? fromBeijingInput(data[key], original.value?.[key]) : null
        }
      }
      if (kind.value === 'members') {
        data.positions = data.positions.split('\n').map(value => value.trim()).filter(Boolean)
      }
      await saveProgram(props.conferenceId, kind.value, data, original.value?.id, original.value?.etag)
      form.value = null
      message.value = '已保存。'
    } else if (action === 'delete') {
      await deleteProgram(props.conferenceId, kind.value, item.id, item.etag)
      form.value = null
    } else if (action === 'upload') {
      if (!item) return
      const data = new FormData()
      data.append('file', item)
      const file = await request(
        `/manage/conferences/${props.conferenceId}/files/portal/${kind.value === 'announcements' ? 'announcement' : 'resource'}`,
        { method: 'POST', data },
      )
      form.value[kind.value === 'announcements' ? 'pdf_file_id' : 'file_id'] = file.id
      message.value = `已上传 ${file.original_name}，保存表单后完成关联。`
    } else {
      form.value = null
    }

    items.value = await listProgram(props.conferenceId, kind.value)
    if (action === 'save' || action === 'delete') {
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
  <section class="content-manager">
    <!-- 顶部标题与刷新 -->
    <div class="refresh-heading">
      <h3>公告、资料与会议成员</h3>
      <RefreshButton label="刷新" :busy="busy" :disabled="busy" @click="run()" />
    </div>

    <!-- 分类切换与关闭 -->
    <div class="actions">
      <button
        v-for="[key, label] in [['announcements', '会议公告'], ['resources', '下载资料'], ['members', '主席与委员会']]"
        :key="key"
        :disabled="busy"
        :class="{ secondary: kind !== key }"
        @click="kind = key; run()"
      >
        {{ label }}
      </button>
      <button class="secondary" :disabled="busy" @click="emit('close')">关闭</button>
    </div>

    <!-- 状态提示与新增入口 -->
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="message" class="form-notice" role="status">{{ message }}</p>
    <button :disabled="busy" @click="edit()">新增</button>

    <!-- 新增 / 编辑表单 -->
    <form v-if="form" @submit.prevent="run('save')">
      <fieldset :disabled="busy">
        <legend>{{ original ? '编辑资料' : '新增资料' }}</legend>

        <!-- 主席与委员会成员表单 -->
        <template v-if="kind === 'members'">
          <label>
            姓名
            <input v-model="form.name" required maxlength="100">
          </label>
          <label>
            关联账号编号（选填）
            <input v-model="form.user_id" inputmode="numeric" pattern="[1-9][0-9]*">
          </label>
          <label>
            个人主页
            <input v-model="form.homepage_url" type="url" maxlength="2048">
          </label>
          <label>
            简介
            <textarea v-model="form.biography" maxlength="50000" />
          </label>
          <label>
            职务（每行一项）
            <textarea v-model="form.positions" required placeholder="会议主席&#10;程序委员会成员" />
          </label>
          <p class="form-hint">成员资料将公开展示。</p>
        </template>

        <!-- 会议公告 / 下载资料表单 -->
        <template v-else>
          <label>
            标题
            <input v-model="form.title" required maxlength="200">
          </label>
          <template v-if="kind === 'announcements'">
            <label>
              正文
              <textarea v-model="form.content" maxlength="50000" :required="form.is_published" />
            </label>
            <label>
              发布单位
              <input v-model="form.publisher_name" maxlength="200" :required="form.is_published">
            </label>
            <label>
              生效时间（北京时间）
              <input v-model="form.valid_from" type="datetime-local" step="1" :required="form.is_published">
            </label>
            <label>
              结束时间（北京时间）
              <input v-model="form.valid_until" type="datetime-local" step="1" :required="form.is_published">
            </label>
            <label class="check">
              <input v-model="form.is_urgent" type="checkbox">紧急通知
            </label>
          </template>
          <label v-else>
            资料说明
            <textarea v-model="form.description" maxlength="50000" />
          </label>

          <label>
            附件（最多10MB，公告仅支持PDF）
            <input
              :key="fileKey"
              type="file"
              :accept="kind === 'announcements' ? '.pdf' : '.pdf,.doc,.docx,.ppt,.pptx,.png,.jpg,.jpeg,.zip'"
              @change="run('upload', $event.target.files[0])"
            >
          </label>
          <p v-if="form.pdf_file_id || form.file_id">
            已关联文件
            <a :href="`/api/files/${form.pdf_file_id || form.file_id}/content?disposition=attachment`">下载查看</a>
            <button
              type="button"
              class="secondary"
              @click="kind === 'announcements' ? form.pdf_file_id = null : form.file_id = null"
            >
              移除附件
            </button>
          </p>
          <label class="check">
            <input v-model="form.is_published" type="checkbox">发布
          </label>
        </template>

        <label v-if="kind !== 'announcements'">
          展示顺序
          <input v-model.number="form.display_order" type="number" min="0" max="2147483647" required>
        </label>
        <div class="actions">
          <button type="submit">保存</button>
          <button type="button" class="secondary" @click="form = null">取消</button>
        </div>
      </fieldset>
    </form>

    <!-- 会议公告表格 -->
    <div v-if="kind === 'announcements' && items.length" class="table-scroll">
      <table>
        <thead>
          <tr>
            <th>标题</th>
            <th>最后保存时间</th>
            <th>有效时间（北京时间）</th>
            <th>发布单位</th>
            <th>状态</th>
            <th>PDF附件</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in items" :key="item.id">
            <td>
              <button class="text-link" :disabled="busy" @click="edit(item)">{{ item.title }}</button>
              <span v-if="item.is_urgent"> · 紧急</span>
            </td>
            <td>{{ formatPaperDate(item.updated_at) }}</td>
            <td>{{ formatPaperDate(item.valid_from) }}<br>至 {{ formatPaperDate(item.valid_until) }}</td>
            <td>{{ item.publisher_name || '未填写' }}</td>
            <td>{{ item.is_published ? '已发布' : '未发布' }}</td>
            <td>
              <template v-if="item.pdf_file_id">
                <a :href="`/api/files/${item.pdf_file_id}/content`" target="_blank" rel="noopener">预览</a> · <a :href="`/api/files/${item.pdf_file_id}/content?disposition=attachment`">下载</a>
              </template>
              <span v-else>无附件</span>
            </td>
            <td>
              <button class="secondary" :disabled="busy" @click="edit(item)">编辑</button>
              <button class="secondary" :disabled="busy" @click="run('delete', item)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 下载资料 / 委员会成员列表 -->
    <template v-if="kind !== 'announcements'">
      <article v-for="item in items" :key="item.id">
        <strong>{{ item.title || item.name }}</strong>
        <p>{{ kind === 'members' ? item.positions.join('、') : item.is_published ? '已发布' : '未发布' }}</p>
        <div class="actions">
          <button class="secondary" :disabled="busy" @click="edit(item)">编辑</button>
          <button class="secondary" :disabled="busy" @click="run('delete',item)">删除</button>
        </div>
      </article>
    </template>
    <p v-if="!items.length">暂无资料。</p>
  </section>
</template>

<style scoped>
.table-scroll { overflow-x:auto; margin-top:20px; } table { min-width:850px; width:100%; border-collapse:collapse; } th,td { padding:12px; text-align:left; border-bottom:1px solid #ddd; vertical-align:top; } .text-link { background:none; border:0; padding:0; color:#426d7c; font:inherit; text-align:left; }
.content-manager { margin-top:24px; padding:20px; border:1px solid #e3e3e3; border-radius: 3px; } .actions { display:flex; flex-wrap:wrap; gap:10px; margin:12px 0; } fieldset { border:0; display:grid; gap:14px; padding:16px 0; } label { display:grid; gap:6px; } textarea { min-height:90px; } .check { display:flex; align-items:center; } .check input { width:auto; } article { padding:16px 0; border-top:1px solid #e3e3e3; }
</style>
