<script setup>
import { onMounted, ref } from 'vue'
import { getPublication, setPublication, getOrganizations, saveOrganization, deleteOrganization, uploadOrganizationLogo } from '../../api/portal'

// 组件属性与事件
const props = defineProps({ conferenceId: { type: String, required: true } })
const emit = defineEmits(['close', 'updated', 'session-expired', 'busy', 'navigate'])

// 发布状态与组织单位数据
const status = ref(null)
const organizations = ref([])
const publicationEtag = ref('') // 发布状态版本标记
const organizationEtag = ref('') // 单位列表版本标记

// 交互与表单状态
const busy = ref(false)
const error = ref('')
const notice = ref('')
const conflict = ref(false)
const editingId = ref('') // 空字符串表示新增模式
const deleteId = ref('') // 待确认删除的单位编号
const form = ref({ name: '', organization_type: 'host', website_url: '', display_order: 0, logo_file_id: null })

// 清空单位表单，切回新增模式
function resetForm() {
  editingId.value = ''
  form.value = { name: '', organization_type: 'host', website_url: '', display_order: 0, logo_file_id: null }
}

// 用列表中的单位资料填入独立表单，避免直接修改列表
function editOrganization(item) {
  editingId.value = item.id
  form.value = {
    name: item.name,
    organization_type: item.organization_type,
    website_url: item.website_url || '',
    display_order: item.display_order,
    logo_file_id: item.logo_file_id,
  }
  deleteId.value = ''
}

/** 上传选中的图片，保留文件编号供保存单位使用。失败时保持原图和表单。 */
async function uploadLogo(event) {
  const input = event.target
  const file = input.files?.[0]
  if (!file || busy.value) return

  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''
  try {
    if (file.size > 2 * 1024 * 1024) throw new Error('Logo大小不能超过2MB。')
    const uploaded = await uploadOrganizationLogo(props.conferenceId, file)
    form.value.logo_file_id = uploaded.id
    notice.value = 'Logo已上传，保存单位后生效。'
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '上传失败，请重试。'
  } finally {
    input.value = ''
    busy.value = false
    emit('busy', false)
  }
}

/**
 * 重新读取两个区域的资料，各自保存对应的版本。
 * 中间如有其他管理员修改，后续写请求会由版本检查拒绝。
 */
async function load() {
  const [publication, units] = await Promise.all([
    getPublication(props.conferenceId),
    getOrganizations(props.conferenceId),
  ])
  status.value = publication.data
  publicationEtag.value = publication.etag
  organizations.value = units.data.items
  organizationEtag.value = units.etag
  emit('updated', publication.data)
}

/**
 * action为load、save、delete或publish，value为单位编号或目标公开状态。
 * 请求失败保留表单；版本冲突后需重新加载，再确认资料。
 */
async function run(action, value = null) {
  if (busy.value) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''

  try {
    if (action === 'save') {
      await saveOrganization(props.conferenceId, form.value, organizationEtag.value, editingId.value)
      resetForm()
      notice.value = '单位资料已保存。'
    } else if (action === 'delete') {
      await deleteOrganization(props.conferenceId, value, organizationEtag.value)
      if (editingId.value === value) resetForm()
      deleteId.value = ''
      notice.value = '单位展示已删除。'
    } else if (action === 'publish') {
      await setPublication(props.conferenceId, value, publicationEtag.value)
      notice.value = value ? '会议已发布，可在公开会议列表查看。' : '会议已下架，已有资料保留。'
    } else resetForm()

    await load()
    conflict.value = false
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    conflict.value = failure.code === 'CONFERENCE_CONFLICT'
    error.value = conflict.value
      ? '会议内容已变化，请先保留输入，再重新加载检查。'
      : failure.message || '操作失败，请稍后重试。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

onMounted(() => run('load'))
</script>

<template>
  <section class="publication-editor" aria-label="单位与会议发布" :aria-busy="busy">
    <!-- 标题与反馈提示 -->
    <h3>单位与会议发布</h3>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>

    <template v-if="status">
      <!-- 发布状态与前置条件检查 -->
      <p>{{ status.name }} · {{ status.is_published ? '已发布' : '未公开' }}</p>
      <div v-if="status.missing_fields.length" class="requirements">
        <p>发布前请补充：</p>
        <ul>
          <li v-for="field in status.missing_fields" :key="field">
            <button
              v-if="field !== '主办单位'"
              class="text-button"
              @click="emit('navigate', ['会议介绍','征文说明','论文写作要求','会议地点'].includes(field) ? 'editing' : 'timeline')"
            >
              {{ field }} →
            </button>
            <span v-else>{{ field }}（下方添加）</span>
          </li>
        </ul>
      </div>
      <p v-else class="form-hint">基本资料、时间配置和主办单位已填写。</p>

      <div class="actions">
        <button
          v-if="!status.is_published"
          :disabled="busy || conflict || status.missing_fields.length > 0"
          @click="run('publish', true)"
        >
          发布会议
        </button>
        <button v-else class="secondary" :disabled="busy || conflict" @click="run('publish', false)">
          下架会议
        </button>
      </div>

      <!-- 主办与协办单位列表 -->
      <h4>主办与协办单位</h4>
      <ul class="unit-list">
        <li v-for="item in organizations" :key="item.id">
          <div>
            <img
              v-if="item.logo_file_id"
              class="unit-logo"
              :src="`/api/files/${item.logo_file_id}/content`"
              :alt="`${item.name} Logo`"
            />
            <strong>{{ item.name }}</strong>
            <small>{{ item.organization_type === 'host' ? '主办单位' : '协办单位' }} · 顺序 {{ item.display_order }}</small>
            <a v-if="item.website_url" :href="item.website_url" target="_blank" rel="noopener noreferrer">访问官网</a>
          </div>
          <div class="unit-actions">
            <button class="secondary" :disabled="busy || conflict" @click="editOrganization(item)">编辑</button>
            <button
              v-if="deleteId !== item.id"
              class="secondary"
              :disabled="busy || conflict"
              @click="deleteId = item.id"
            >
              删除
            </button>
            <template v-else>
              <button :disabled="busy || conflict" @click="run('delete', item.id)">确认删除</button>
              <button class="secondary" :disabled="busy" @click="deleteId = ''">取消</button>
            </template>
          </div>
        </li>
      </ul>
      <p v-if="!organizations.length" class="form-hint">尚未添加组织单位。</p>

      <!-- 新增与编辑单位表单 -->
      <form @submit.prevent="run('save')">
        <h4>{{ editingId ? '编辑单位' : '新增单位' }}</h4>
        <label for="organization-name">单位名称</label>
        <input id="organization-name" v-model="form.name" required :disabled="busy" />

        <label for="organization-type">类型</label>
        <select id="organization-type" v-model="form.organization_type" :disabled="busy">
          <option value="host">主办单位</option>
          <option value="co_host">协办单位</option>
        </select>

        <label for="organization-website">官网链接（选填）</label>
        <input
          id="organization-website"
          v-model="form.website_url"
          type="url"
          placeholder="https://example.com"
          :disabled="busy"
        />

        <label for="organization-order">展示顺序</label>
        <input
          id="organization-order"
          v-model.number="form.display_order"
          type="number"
          min="0"
          max="2147483647"
          step="1"
          required
          :disabled="busy"
        />

        <label for="organization-logo">单位Logo（选填）</label>
        <input
          id="organization-logo"
          type="file"
          accept="image/png,image/jpeg"
          :disabled="busy || conflict"
          @change="uploadLogo"
        />
        <p class="form-hint">支持PNG、JPEG，最大2MB，尺寸不超过4096×4096。</p>

        <div v-if="form.logo_file_id" class="actions">
          <img class="unit-logo" :src="`/api/files/${form.logo_file_id}/content`" alt="所选Logo预览" />
          <button type="button" class="secondary" :disabled="busy" @click="form.logo_file_id = null">移除Logo</button>
        </div>
        <div class="actions">
          <button :disabled="busy || conflict">保存单位</button>
          <button v-if="editingId" type="button" class="secondary" :disabled="busy" @click="resetForm">取消编辑</button>
        </div>
      </form>
    </template>

    <!-- 底部刷新与关闭 -->
    <div class="actions">
      <button class="secondary" :disabled="busy" @click="run('load')">重新加载检查</button>
      <button class="secondary" :disabled="busy" @click="emit('close')">关闭</button>
    </div>
  </section>
</template>

<style scoped>
.publication-editor { margin-top: 24px; padding-top: 16px; border-top: 1px solid #e3e3e3; }
h3 { font-size: 17px; }
.requirements { padding: 10px 18px; border-radius: 3px; background: #faf7ed; }
.requirements ul { columns: 2; padding-left: 18px; line-height: 1.8; }
.unit-list { list-style: none; padding: 0; }
.unit-list li { display: flex; gap: 12px; justify-content: space-between; padding: 14px 0; border-bottom: 1px solid #e9e9e9; }
.unit-list li > div { min-width: 0; overflow-wrap: anywhere; }
small { display: block; margin: 6px 0; color: #73787b; }
a { color: #476f80; }
.unit-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.unit-logo { display: block; width: 96px; height: 72px; object-fit: contain; margin-bottom: 8px; }
@media(max-width:540px) { .unit-list li { flex-direction: column; } .requirements ul { columns: 1; } }
</style>
