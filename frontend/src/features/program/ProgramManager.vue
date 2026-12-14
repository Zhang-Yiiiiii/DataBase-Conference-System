<script setup>
import TopicEditor from './TopicEditor.vue'
import ReportEditor from './ReportEditor.vue'
import GuestEditor from './GuestEditor.vue'
import { useRequest } from '../../utils/useRequest.js'
import { computed, onMounted, ref } from 'vue'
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
const { busy, error, notice: message, run } = useRequest(props, emit)
const tab = ref('topics') // topics | guests | talks
const search = ref('')
const editing = ref(null) // 当前编辑的专题或报告，新增时为 null
const filename = ref('')
const uploadKey = ref(0) // 用于重置文件输入框
const showForm = ref(false)
const expertId = ref('') // 正在编辑个人资料的嘉宾 user_id

// 三类表单数据模型
const emptyTopic = () => ({ name: '', description: '', planned_talk_count: 0, is_published: false })
const emptyTalk = () => ({
  topic_id: '',
  speaker_id: '',
  title: '',
  description: '',
  slides_file_id: null,
  slides_public: false,
  is_published: false,
})
const emptyGuest = () => ({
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

const topic = ref(emptyTopic())
const talk = ref(emptyTalk())
const guest = ref(emptyGuest())

// 按姓名、邮箱或单位筛选嘉宾
const visibleGuests = computed(() =>
  guests.value.filter(item =>
    `${item.name || ''} ${item.email} ${item.institution || ''}`
      .toLowerCase()
      .includes(search.value.trim().toLowerCase()),
  ),
)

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
    guest.value.photo_file_id = (await request('/me/files/photo', { method: 'POST', data })).id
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

// 重置表单与编辑态
function reset() {
  showForm.value = false
  editing.value = null
  filename.value = ''
  uploadKey.value++
  expertId.value = ''
  guest.value = emptyGuest()
  topic.value = emptyTopic()
  talk.value = emptyTalk()
}

// 进入专题或报告的编辑状态并回填字段
function edit(item) {
  reset()
  editing.value = item
  showForm.value = true
  const form = tab.value === 'topics' ? topic.value : talk.value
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
      data = { ...guest.value }
      for (const key of ['gender', 'address', 'postal_code', 'homepage', 'biography']) {
        data[key] = data[key].trim() || null
      }
    } else {
      data = { ...(tab.value === 'topics' ? topic.value : talk.value) }
      data.description = data.description.trim() || null
    }
    const result = await saveProgram(props.conferenceId, tab.value, data, editing.value?.id, editing.value?.etag)
    message.value = tab.value === 'guests'
      ? (result.account_created ? '嘉宾已添加，初始密码邮件待发送。' : '已添加嘉宾身份。')
      : '已保存。'
    reset()
    await reload()
  })
}

// 删除专题、报告或移除嘉宾身份
async function remove(item) {
  if (!await confirmAction('确认移除此项？')) return
  await run(async () => {
    await deleteProgram(props.conferenceId, tab.value, item.id || item.user_id, item.etag)
    reset()
    await reload()
    message.value = '已移除。'
  })
}

// 移除讲稿时一并取消公开下载。
function removeSlides() {
  talk.value.slides_file_id = null
  talk.value.slides_public = false
  filename.value = ''
}

// 上传报告讲稿文件
async function upload(event) {
  const file = event.target.files[0]
  if (!file) return
  await run(async () => {
    const result = await uploadSlides(props.conferenceId, file)
    talk.value.slides_file_id = result.id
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

        <TopicEditor v-if="tab === 'topics'" v-model="topic" />
        <ReportEditor
          v-else-if="tab === 'talks'"
          v-model="talk"
          :topics="topics"
          :guests="guests"
          :upload-key="uploadKey"
          :filename="filename"
          @upload="upload"
          @remove="removeSlides"
        />
        <GuestEditor v-else v-model="guest" :upload-key="uploadKey" @photo="uploadGuestPhoto" />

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
        @busy="expertBusy"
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
label, fieldset :deep(label) { display:grid; gap:6px; }
fieldset :deep(label.check) { display:flex; align-items:center; }
fieldset :deep(.check input) { width:auto; }
fieldset :deep(textarea) { min-height:90px; }
article { padding:18px 0; border-top:1px solid #e0e7e2; overflow-wrap:anywhere; } .content { white-space:pre-wrap; }
</style>
