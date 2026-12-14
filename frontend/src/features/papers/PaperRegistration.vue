<script setup>
import { formatDateTime } from '../../utils/datetime.js'
import { nextTick, ref, watch } from 'vue'
import { registerPaper, updatePaper } from '../../api/papers.js'
import { createPaperForm, editPaperForm, registrationPayload, paperTypes } from './form.js'
import PaperFiles from './PaperFiles.vue'

// 组件属性与事件
const props = defineProps({
  conference: { type: Object, required: true },
  profile: { type: Object, required: true },
  disabled: Boolean,
  paper: { type: Object, default: null }, // 非空时进入修改模式
  etag: { type: String, default: '' },
})

const emit = defineEmits(['registered', 'cancel', 'busy', 'session-expired', 'reload'])

// 表单数据与区块导航配置
const form = ref(props.paper ? editPaperForm(props.paper) : createPaperForm(props.profile))
const formElement = ref(null)
const formSections = ['基本信息', '领域关键词', '署名单位', '署名作者', '正文与补充材料']

// 提交、上传与冲突状态
const busy = ref(false)
const uploading = ref(false)
const error = ref('')
const errorElement = ref(null)
const conflict = ref(false)

// 文件展示状态与动态行临时键计数器
const bodyFile = ref(props.paper?.body_file || null)
const attachments = ref([...(props.paper?.attachments || [])])
let nextUnit = 2
let nextAuthor = 2

// 快捷定位不切换页面，已填写内容继续留在同一表单。
function goToSection(index) {
  const section = formElement.value?.querySelectorAll(':scope > fieldset')[index]
  section?.scrollIntoView({ block: 'start', behavior: 'auto' })
}

// 保存失败时把错误带到视野内，避免错误留在长表单顶部。
watch(error, async value => {
  if (!value) return
  await nextTick()
  errorElement.value?.focus()
  errorElement.value?.scrollIntoView({ block: 'center' })
})

// 文件编号写入待保存表单，文件名等展示信息留在组件状态中
function setBody(file) {
  bodyFile.value = file
  form.value.body_file_id = file?.id || null
}

function setAttachments(files) {
  attachments.value = files
  form.value.attachment_file_ids = files.map(file => file.id)
}

// 上传仅暂存文件，保存论文时才建立关联。
function fileBusy(value) {
  uploading.value = value
  busy.value = value
  emit('busy', value)
}

// 新增的临时标识不会因删除或移动而重复
function addUnit() {
  form.value.affiliations.push({
    client_key: `unit-${nextUnit++}`,
    institution: '',
    department: '',
    postal_code: '',
  })
}

// 删除单位时一并清除各作者的选择；保存前仍要求每位作者至少选择一个单位
function removeUnit(key) {
  form.value.affiliations = form.value.affiliations.filter(unit => unit.client_key !== key)
  for (const author of form.value.authors) {
    author.affiliation_keys = author.affiliation_keys.filter(value => value !== key)
  }
}

// 追加新作者行
function addAuthor() {
  form.value.authors.push({
    key: `author-${nextAuthor++}`,
    name: '',
    pinyin: '',
    email: '',
    is_co_first: false,
    corresponding_order: null,
    affiliation_keys: [],
  })
}

// 上下移动只改变表单顺序，提交时统一计算author_order
function moveAuthor(index, step) {
  const target = index + step
  if (target < 0 || target >= form.value.authors.length) return
  const [author] = form.value.authors.splice(index, 1)
  form.value.authors.splice(target, 0, author)
}

/** 校验表单中的跨项关系，再提交登记；失败保留全部输入，成功交给父组件显示详情。 */
async function submit() {
  if (busy.value || props.disabled) return
  error.value = ''

  const data = registrationPayload(form.value)
  const emails = data.authors.map(author => author.email.trim().toLowerCase())
  const corresponding = data.authors.map(author => author.corresponding_order).filter(order => order !== null)
  const keywords = data.keywords.map(keyword => keyword.keyword_en.trim().toLowerCase())

  // 提交前跨字段完整性校验
  if (!emails.includes(props.profile.email.toLowerCase())) {
    error.value = '作者中必须包含你的登录邮箱。'
  } else if (new Set(emails).size !== emails.length) {
    error.value = '作者邮箱不能重复。'
  } else if (!corresponding.length) {
    error.value = '请至少指定一位通讯作者。'
  } else if (new Set(corresponding).size !== corresponding.length) {
    error.value = '通讯作者次序不能重复。'
  } else if (data.authors.some(author => !author.affiliation_keys.length)) {
    error.value = '每位作者至少选择一个署名单位。'
  } else if (new Set(keywords).size !== keywords.length) {
    error.value = '英文关键词不能重复。'
  }
  if (error.value) return

  busy.value = true
  emit('busy', true)

  try {
    const result = props.paper
      ? await updatePaper(props.paper.id, data, props.etag)
      : await registerPaper(props.conference.id, data)
    emit('registered', result.data)
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    conflict.value = ['PAPER_CONFLICT', 'AUTHORS_LOCKED', 'PAPER_LOCKED'].includes(failure.code)
    error.value = failure.message || '登记结果暂未确认，请先刷新“我的论文”检查是否已登记，再决定是否重试。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}
</script>

<template>
  <form ref="formElement" class="paper-form" aria-label="论文登记" :aria-busy="busy" @submit.prevent="submit">
    <!-- 顶部标题、时间说明与错误反馈 -->
    <h3>{{ paper ? '修改论文' : '登记论文' }} · {{ conference.name }}</h3>
    <p class="form-hint">
      北京时间：投稿开始 {{ formatDateTime(conference.submission_opens_at) }}；摘要截止 {{ formatDateTime(conference.abstract_due_at) }}；正文截止 {{ formatDateTime(conference.paper_due_at) }}。
    </p>
    <p class="form-hint">正文可以在登记后补交，上传或移除文件后请保存论文。</p>
    <p v-if="paper?.authors_locked" class="form-hint">
      摘要截止后不能增删作者或修改作者姓名、邮箱。其他内容可修改到正文截止。
    </p>
    <p v-if="error" ref="errorElement" class="form-error" role="alert" tabindex="-1">{{ error }}</p>

    <!-- 并发冲突或锁定时的重新加载入口 -->
    <template v-if="conflict">
      <p class="form-hint">重新加载会替换当前输入，请先保留需要的内容。</p>
      <button type="button" class="secondary" :disabled="busy || disabled" @click="emit('reload')">
        加载最新论文
      </button>
    </template>

    <!-- 表单分组快捷跳转 -->
    <nav class="form-jumps" aria-label="论文表单分组">
      <button
        v-for="(label, index) in formSections"
        :key="label"
        type="button"
        @click="goToSection(index)"
      >
        {{ label }}
      </button>
    </nav>

    <!-- 基本信息 -->
    <fieldset :disabled="busy || disabled">
      <legend>基本信息</legend>
      <label for="paper-type">论文类型</label>
      <select id="paper-type" v-model="form.paper_type">
        <option v-for="(label, value) in paperTypes" :key="value" :value="value">
          {{ label }}
        </option>
      </select>

      <template v-for="[key, label] in [['title_zh', '中文标题'], ['title_en', '英文标题']]" :key="key">
        <label :for="`paper-${key}`">{{ label }}</label>
        <input :id="`paper-${key}`" v-model="form[key]" required maxlength="500" />
      </template>

      <template v-for="[key, label] in [['abstract_zh', '中文摘要'], ['abstract_en', '英文摘要']]" :key="key">
        <label :for="`paper-${key}`">{{ label }}</label>
        <textarea :id="`paper-${key}`" v-model="form[key]" required maxlength="10000" rows="5"></textarea>
      </template>
    </fieldset>

    <!-- 领域关键词 -->
    <fieldset :disabled="busy || disabled">
      <legend>领域关键词（3～5组）</legend>
      <div v-for="(keyword, index) in form.keywords" :key="index" class="entry keyword-row">
        <div>
          <label :for="`keyword-zh-${index}`">中文关键词 {{ index + 1 }}</label>
          <input :id="`keyword-zh-${index}`" v-model="keyword.keyword_zh" required maxlength="100" />
        </div>
        <div>
          <label :for="`keyword-en-${index}`">英文关键词 {{ index + 1 }}</label>
          <input :id="`keyword-en-${index}`" v-model="keyword.keyword_en" required maxlength="100" />
        </div>
        <button
          type="button"
          class="secondary"
          :disabled="form.keywords.length <= 3"
          @click="form.keywords.splice(index, 1)"
        >
          删除此组
        </button>
      </div>
      <button
        type="button"
        class="secondary"
        :disabled="form.keywords.length >= 5"
        @click="form.keywords.push({ keyword_zh: '', keyword_en: '' })"
      >
        添加关键词
      </button>
    </fieldset>

    <!-- 署名单位 -->
    <fieldset :disabled="busy || disabled">
      <legend>署名单位</legend>
      <div v-for="(unit, index) in form.affiliations" :key="unit.client_key" class="entry">
        <h4>单位 {{ index + 1 }}</h4>
        <div class="field-grid">
          <div
            v-for="[key, label, size] in [['institution', '工作单位', 200], ['department', '二级单位', 200], ['postal_code', '邮编', 20]]"
            :key="key"
          >
            <label :for="`${unit.client_key}-${key}`">{{ label }}</label>
            <input :id="`${unit.client_key}-${key}`" v-model="unit[key]" required :maxlength="size" />
          </div>
        </div>
        <button
          type="button"
          class="secondary"
          :disabled="form.affiliations.length <= 1"
          @click="removeUnit(unit.client_key)"
        >
          删除单位
        </button>
      </div>
      <button type="button" class="secondary" @click="addUnit">添加单位</button>
    </fieldset>

    <!-- 署名作者 -->
    <fieldset :disabled="busy || disabled">
      <legend>署名作者</legend>
      <p class="form-hint">按列表顺序署名。通讯次序：1为一通，2为二通；非通讯作者留空。</p>

      <div v-for="(author, index) in form.authors" :key="author.key" class="entry">
        <h4>作者 {{ index + 1 }}</h4>
        <div class="field-grid">
          <div>
            <label :for="`${author.key}-name`">姓名</label>
            <input
              :id="`${author.key}-name`"
              v-model="author.name"
              required
              maxlength="100"
              :readonly="paper?.authors_locked"
            />
          </div>
          <div>
            <label :for="`${author.key}-pinyin`">拼音</label>
            <input :id="`${author.key}-pinyin`" v-model="author.pinyin" required maxlength="200" />
          </div>
          <div>
            <label :for="`${author.key}-email`">邮箱</label>
            <input
              :id="`${author.key}-email`"
              v-model="author.email"
              type="email"
              required
              maxlength="254"
              :readonly="paper?.authors_locked"
            />
          </div>
        </div>

        <label class="check">
          <input v-model="author.is_co_first" type="checkbox" />共同第一作者
        </label>

        <div>
          <label :for="`${author.key}-corresponding`">通讯作者次序（选填）</label>
          <input
            :id="`${author.key}-corresponding`"
            v-model.number="author.corresponding_order"
            type="number"
            min="1"
            max="2147483647"
            step="1"
          />
        </div>

        <p>署名单位（至少选择一个）</p>
        <label v-for="(unit, unitIndex) in form.affiliations" :key="unit.client_key" class="check">
          <input v-model="author.affiliation_keys" type="checkbox" :value="unit.client_key" />
          单位 {{ unitIndex + 1 }}：{{ unit.institution || '待填写' }} · {{ unit.department }}
        </label>

        <div class="actions">
          <button type="button" class="secondary" :disabled="index === 0" @click="moveAuthor(index, -1)">
            上移
          </button>
          <button
            type="button"
            class="secondary"
            :disabled="index === form.authors.length - 1"
            @click="moveAuthor(index, 1)"
          >
            下移
          </button>
          <button
            type="button"
            class="secondary"
            :disabled="paper?.authors_locked || form.authors.length <= 1"
            @click="form.authors.splice(index, 1)"
          >
            删除作者
          </button>
        </div>
      </div>

      <button type="button" class="secondary" :disabled="paper?.authors_locked" @click="addAuthor">
        添加作者
      </button>
    </fieldset>

    <!-- 正文与补充材料上传 -->
    <PaperFiles
      :conference-id="conference.id"
      :paper-id="paper?.id || null"
      :body="bodyFile"
      :attachments="attachments"
      :disabled="busy || disabled || conflict"
      @update:body="setBody"
      @update:attachments="setAttachments"
      @busy="fileBusy"
      @session-expired="emit('session-expired')"
    />

    <!-- 表单提交与取消按钮 -->
    <div class="actions form-actions">
      <button :disabled="busy || disabled || conflict">
        {{ uploading ? '正在上传文件…' : busy ? '正在保存…' : paper ? '保存修改' : '登记论文' }}
      </button>
      <button type="button" class="secondary" :disabled="busy" @click="emit('cancel')">取消</button>
    </div>
  </form>
</template>

<style scoped>
fieldset { min-width: 0; border: 1px solid #e3e3e3; border-radius: 3px; margin: 18px 0; padding: 16px; }
legend { font-weight: 600; }
.entry { padding-bottom: 16px; margin-bottom: 16px; border-bottom: 1px solid #e9e9e9; }
.check { display: flex; align-items: center; gap: 8px; overflow-wrap: anywhere; }
.check input { width: auto; margin: 0; }
</style>
