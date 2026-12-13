<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import RefreshButton from '../../components/RefreshButton.vue'
import ExpertPersonalEditor from '../reviewers/ExpertPersonalEditor.vue'
import ReviewerImport from '../reviewers/ReviewerImport.vue'
import { request } from '../../api/client.js'
import { confirmAction } from '../../components/confirmation.js'
import { listProgram, saveProgram, deleteProgram, getGuests, uploadSlides } from '../../api/program.js'

// 组件属性与事件
const props = defineProps({ conferenceId: { type: String, required: true } })
const emit = defineEmits(['close', 'busy', 'session-expired'])

// 列表、界面与编辑状态
const topics = ref([])
const talks = ref([])
const guests = ref([])
const busy = ref(false)
const error = ref('')
const message = ref('')
const tab = ref('topics') // topics | guests | talks
const search = ref('')
const editing = ref(null) // 当前编辑的专题或报告，新增时为 null
const filename = ref('')
const uploadKey = ref(0) // 用于重置文件输入框
const showForm = ref(false)
const expertId = ref('') // 正在编辑个人资料的嘉宾 user_id

// 三类表单数据模型
const topic = reactive({ name: '', description: '', planned_talk_count: 0, is_published: false })
const talk = reactive({
  topic_id: '',
  speaker_id: '',
  title: '',
  description: '',
  slides_file_id: null,
  slides_public: false,
  is_published: false,
})
const guest = reactive({
  email: '',
  name: '',
  institution: '',
  department: '',
  gender: '',
  address: '',
  postal_code: '',
  homepage: '',
  biography: '',
  photo_file_id: null,
})

// 嘉宾搜索过滤与字段配置
const visibleGuests = computed(() =>
  guests.value.filter(item =>
    `${item.name || ''} ${item.email} ${item.institution || ''}`
      .toLowerCase()
      .includes(search.value.trim().toLowerCase()),
  ),
)

const guestFields = [
  ['name', '姓名', 100],
  ['institution', '单位', 200],
  ['department', '二级单位', 200],
  ['address', '通讯地址', 500],
  ['postal_code', '邮编', 20],
  ['homepage', '个人主页', 2048],
]

// 嘉宾资料子编辑器回调
function expertUpdated(profile) {
  const item = guests.value.find(item => item.user_id === profile.id)
  if (item) Object.assign(item, profile)
}

function expertBusy(value) {
  busy.value = value
  emit('busy', value)
}

// 为待创建的新嘉宾上传头像照片
async function uploadGuestPhoto(file) {
  if (!file) return
  await run(async () => {
    const data = new FormData()
    data.append('file', file)
    guest.photo_file_id = (await request('/me/files/photo', { method: 'POST', data })).id
    message.value = '照片已上传，保存新嘉宾后关联。'
  })
}

// 读取全部嘉宾供报告选择；逐页请求，不遗漏第100位以后的嘉宾。
async function reload() {
  const [topicRows, talkRows] = await Promise.all([
    listProgram(props.conferenceId, 'topics'),
    listProgram(props.conferenceId, 'talks'),
  ])
  const rows = []
  let page = 1
  let result
  do {
    result = await getGuests(props.conferenceId, page++)
    rows.push(...result.items)
  } while (rows.length < result.total && result.items.length)
  topics.value = topicRows
  talks.value = talkRows
  guests.value = rows
}

// 保存期间通知父组件禁用关闭和退出；接口错误保留表单供用户处理。
async function run(action) {
  if (busy.value) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  message.value = ''
  try {
    await action()
  } catch (failure) {
    error.value = failure.message
    if (failure.status === 401) emit('session-expired')
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 重置表单与编辑态
function reset() {
  showForm.value = false
  editing.value = null
  filename.value = ''
  uploadKey.value++
  expertId.value = ''
  guest.photo_file_id = null
  Object.assign(topic, { name: '', description: '', planned_talk_count: 0, is_published: false })
  Object.assign(talk, {
    topic_id: '',
    speaker_id: '',
    title: '',
    description: '',
    slides_file_id: null,
    slides_public: false,
    is_published: false,
  })
}

// 进入专题或报告的编辑状态并回填字段
function edit(item) {
  reset()
  editing.value = item
  showForm.value = true
  const form = tab.value === 'topics' ? topic : talk
  for (const key of Object.keys(form)) {
    form[key] = item[key] ?? (key === 'slides_file_id' ? null : '')
  }
  filename.value = item.slides_name || ''
}

// 保存当前标签页的专题、报告或嘉宾
async function save() {
  await run(async () => {
    let data
    if (tab.value === 'guests') {
      data = { ...guest }
      for (const key of ['gender', 'address', 'postal_code', 'homepage', 'biography']) {
        data[key] = data[key].trim() || null
      }
    } else {
      data = { ...(tab.value === 'topics' ? topic : talk) }
      data.description = data.description.trim() || null
    }
    const result = await saveProgram(props.conferenceId, tab.value, data, editing.value?.id, editing.value?.etag)
    message.value = tab.value === 'guests'
      ? (result.account_created ? '嘉宾已添加，初始密码邮件待发送。' : '已添加嘉宾身份。')
      : '已保存。'
    reset()
    await reload()
    window.dispatchEvent(new Event('conference-publication-changed'))
  })
}

// 删除专题、报告或移除嘉宾身份
async function remove(item) {
  if (!await confirmAction('确认移除此项？')) return
  await run(async () => {
    await deleteProgram(props.conferenceId, tab.value, item.id || item.user_id, item.etag)
    reset()
    await reload()
    window.dispatchEvent(new Event('conference-publication-changed'))
    message.value = '已移除。'
  })
}

// 上传报告讲稿文件
async function upload(event) {
  const file = event.target.files[0]
  if (!file) return
  await run(async () => {
    const result = await uploadSlides(props.conferenceId, file)
    talk.slides_file_id = result.id
    filename.value = file.name
    message.value = '讲稿已上传，请保存报告完成关联。'
  })
}

onMounted(() => run(reload))
</script>

<template>
  <section class="program-manager" :aria-busy="busy">
    <!-- 顶部标题、刷新与关闭 -->
    <div class="heading">
      <div class="refresh-heading">
        <h3>专题、嘉宾与主题报告</h3>
        <RefreshButton label="刷新资料" :busy="busy" :disabled="busy" @click="run(reload)" />
      </div>
      <button class="secondary" :disabled="busy" @click="emit('close')">关闭</button>
    </div>

    <!-- 分类标签切换 -->
    <nav class="actions" aria-label="报告管理分类">
      <button
        v-for="[value, label] in [['topics', '专题'], ['guests', '嘉宾'], ['talks', '主题报告']]"
        :key="value"
        :disabled="busy"
        :class="{ secondary: tab !== value }"
        @click="tab = value; reset()"
      >
        {{ label }}
      </button>
    </nav>

    <!-- 状态提示与新增入口 -->
    <p v-if="error" role="alert" class="form-error">{{ error }}</p>
    <p v-if="message" class="form-notice" role="status">{{ message }}</p>
    <p class="form-hint">报告时间和地点请在“会议日程”中设置。</p>
    <div class="actions">
      <button :disabled="busy" @click="reset(); showForm = true">
        新增{{ tab === 'topics' ? '专题' : tab === 'talks' ? '报告' : '嘉宾' }}
      </button>
    </div>

    <!-- 新增 / 编辑表单 -->
    <form v-if="showForm" @submit.prevent="save">
      <fieldset :disabled="busy">
        <legend>{{ editing ? '编辑' : '新增' }}{{ tab === 'topics' ? '专题' : tab === 'talks' ? '报告' : '嘉宾' }}</legend>

        <!-- 专题表单 -->
        <template v-if="tab === 'topics'">
          <label>
            专题名称
            <input v-model="topic.name" required maxlength="200">
          </label>
          <label>
            专题简介
            <textarea v-model="topic.description" maxlength="50000" />
          </label>
          <label>
            计划报告数量
            <input v-model.number="topic.planned_talk_count" required type="number" min="0" max="2147483647">
          </label>
          <label class="check">
            <input v-model="topic.is_published" type="checkbox">发布专题
          </label>
        </template>

        <!-- 主题报告表单 -->
        <template v-else-if="tab === 'talks'">
          <label>
            所属专题
            <select v-model="talk.topic_id" required>
              <option value="" disabled>请选择</option>
              <option v-for="item in topics" :key="item.id" :value="item.id">
                {{ item.name }}{{ item.is_published ? '' : '（未发布）' }}
              </option>
            </select>
          </label>
          <label>
            报告嘉宾
            <select v-model="talk.speaker_id" required>
              <option value="" disabled>请选择</option>
              <option v-for="item in guests" :key="item.user_id" :value="item.user_id">
                {{ item.name || item.email }} · {{ item.institution }}
              </option>
            </select>
          </label>
          <label>
            报告名称
            <input v-model="talk.title" required maxlength="500">
          </label>
          <label>
            内容简介
            <textarea v-model="talk.description" maxlength="50000" />
          </label>
          <label>
            讲稿（PPT、PPTX、PDF，不超过10MB）
            <input :key="uploadKey" type="file" accept=".ppt,.pptx,.pdf" @change="upload">
          </label>
          <p v-if="talk.slides_file_id">
            {{ filename || '已有讲稿' }}
            <button
              type="button"
              class="secondary"
              @click="talk.slides_file_id = null; talk.slides_public = false; filename = ''"
            >
              移除讲稿
            </button>
          </p>
          <label class="check">
            <input v-model="talk.slides_public" type="checkbox" :disabled="!talk.slides_file_id">公开讲稿下载
          </label>
          <label class="check">
            <input v-model="talk.is_published" type="checkbox">发布报告
          </label>
        </template>

        <!-- 嘉宾表单 -->
        <template v-else>
          <p class="form-hint">新账号将收到初始密码邮件。已有账号的资料请在添加后编辑。</p>
          <label>
            邮箱
            <input v-model="guest.email" type="email" required maxlength="254">
          </label>
          <label v-for="[key, label, maximum] in guestFields" :key="key">
            {{ label }}
            <input
              v-model="guest[key]"
              :required="key === 'name'"
              :type="key === 'homepage' ? 'url' : 'text'"
              :maxlength="maximum"
            >
          </label>
          <label>
            性别
            <select v-model="guest.gender">
              <option value="">未填写</option>
              <option value="male">男</option>
              <option value="female">女</option>
              <option value="other">其他</option>
            </select>
          </label>
          <label>
            个人简介
            <textarea v-model="guest.biography" maxlength="5000" />
          </label>
          <label>
            新账号照片（JPEG、PNG，最多2MB）
            <input
              :key="uploadKey"
              type="file"
              accept=".jpg,.jpeg,.png"
              @change="uploadGuestPhoto($event.target.files[0])"
            >
          </label>
          <div v-if="guest.photo_file_id">
            <img :src="`/api/files/${guest.photo_file_id}/content`" alt="待保存的嘉宾照片" width="80" height="80">
            <button type="button" class="secondary" @click="guest.photo_file_id = null">移除照片</button>
          </div>
        </template>

        <div class="actions">
          <button type="submit">保存</button>
          <button type="button" class="secondary" @click="reset">取消编辑</button>
        </div>
      </fieldset>
    </form>

    <!-- 专题列表 -->
    <template v-if="tab === 'topics'">
      <article v-for="item in topics" :key="item.id">
        <strong>{{ item.name }}</strong>
        <p>计划 {{ item.planned_talk_count }} 场 / 已设置 {{ item.actual_talk_count }} 场 · {{ item.is_published ? '已发布' : '未发布' }}</p>
        <p v-if="item.actual_talk_count > item.planned_talk_count" class="form-hint">
          实际数量超过计划，可调整计划数量。
        </p>
        <div class="actions">
          <button class="secondary" :disabled="busy" @click="edit(item)">编辑</button>
          <button class="secondary" :disabled="busy" @click="remove(item)">删除</button>
        </div>
      </article>
      <p v-if="!topics.length">暂无专题。</p>
    </template>

    <!-- 主题报告列表 -->
    <template v-else-if="tab === 'talks'">
      <article v-for="item in talks" :key="item.id">
        <strong>{{ item.title }}</strong>
        <p>
          {{ item.topic_name }} · {{ item.speaker_name || '嘉宾未填写姓名' }} · {{ item.publicly_visible ? '公开可见' : item.is_published ? '已发布，等待会议或专题发布' : '未发布' }}
        </p>
        <p>{{ item.schedule_id ? '已安排日程' : '待安排时间与地点' }}</p>
        <a v-if="item.slides_file_id" :href="`/api/files/${item.slides_file_id}/content?disposition=attachment`">
          下载讲稿
        </a>
        <div class="actions">
          <button class="secondary" :disabled="busy" @click="edit(item)">编辑</button>
          <button class="secondary" :disabled="busy" @click="remove(item)">删除</button>
        </div>
      </article>
      <p v-if="!talks.length">暂无主题报告，请先添加专题和嘉宾。</p>
    </template>

    <!-- 嘉宾管理与批量导入 -->
    <template v-else>
      <ReviewerImport
        :conference-id="conferenceId"
        kind="guest"
        :disabled="busy"
        @busy="value => { busy = value; emit('busy', value) }"
        @imported="reload().catch(failure => { error = failure.message })"
        @session-expired="emit('session-expired')"
      />
      <label>
        搜索嘉宾
        <input v-model="search" type="search" placeholder="姓名、邮箱或单位">
      </label>
      <ExpertPersonalEditor
        v-if="expertId"
        :key="expertId"
        :conference-id="conferenceId"
        :expert-id="expertId"
        @busy="expertBusy"
        @updated="expertUpdated"
        @close="expertId = ''"
        @session-expired="emit('session-expired')"
      />
      <article v-for="item in visibleGuests" :key="item.user_id">
        <img
          v-if="item.photo_file_id"
          :src="`/api/files/${item.photo_file_id}/content`"
          alt="嘉宾照片"
          width="60"
          height="60"
        >
        <strong>{{ item.name || '未填写姓名' }}</strong>
        <p>{{ item.email }} · {{ item.institution }} {{ item.department }} · {{ item.talk_count }} 场报告</p>
        <details>
          <summary>个人资料</summary>
          <p>通讯地址：{{ item.address || '未填写' }}；邮编：{{ item.postal_code || '未填写' }}</p>
          <p class="content">{{ item.biography || '暂无简介' }}</p>
          <a v-if="item.homepage" :href="item.homepage" target="_blank" rel="noopener noreferrer">个人主页</a>
        </details>
        <button class="secondary" :disabled="busy" @click="expertId = item.user_id">编辑个人资料与照片</button>
        <button class="secondary" :disabled="busy" @click="remove(item)">移除嘉宾身份</button>
      </article>
      <p v-if="!visibleGuests.length">没有符合条件的嘉宾。</p>
    </template>
  </section>
</template>

<style scoped>
.program-manager { margin-top:24px; padding:20px; border:1px solid #e3e3e3; border-radius: 3px; }
.heading,.actions { display:flex; gap:10px; flex-wrap:wrap; align-items:center; justify-content:space-between; }
.actions { justify-content:flex-start; margin:12px 0; }
fieldset { border:0; padding:12px 0; display:grid; gap:14px; }
label { display:grid; gap:6px; } .check { display:flex; align-items:center; }
.check input { width:auto; } textarea { min-height:90px; }
article { padding:18px 0; border-top:1px solid #e0e7e2; overflow-wrap:anywhere; } .content { white-space:pre-wrap; }
</style>
