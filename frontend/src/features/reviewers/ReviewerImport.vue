<script setup>
import { computed, ref } from 'vue'
import { previewReviewers, importReviewers } from '../../api/reviewers.js'

// 组件属性与事件
const props = defineProps({
  conferenceId: { type: String, required: true },
  disabled: Boolean,
  kind: { type: String, default: 'reviewer' },
})
const emit = defineEmits(['busy', 'session-expired', 'imported'])

// 预检/导入结果与交互状态
const result = ref(null)
const busy = ref(false)
const confirmed = ref(false) // 是否已完成最终确认导入
const error = ref('')

// 可提交的有效记录（排除校验失败和跳过的行）
const validRows = computed(() => result.value?.rows.filter(row => row.valid && row.action !== 'skipped') || [])

// 单行处理动作中文标签
const labels = {
  created: '新建账号及身份',
  linked: '新增会议身份',
  skipped: '已有身份，跳过',
  failed: '失败',
}

/** 预览与确认共用请求状态；出现不确定结果后重新预检，重复记录由后端跳过。 */
async function run(action) {
  if (busy.value || props.disabled) return
  busy.value = true
  emit('busy', true)
  error.value = ''

  try {
    await action()
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '请求未完成，请重新预检核对已导入记录。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 上传 CSV 进行预检（不落库）
async function preview(event) {
  const file = event.target.files?.[0]
  if (!file) return

  result.value = null
  confirmed.value = false
  await run(async () => {
    if (file.size > 2 * 1024 * 1024) throw new Error('CSV文件不能超过2MB。')
    result.value = await previewReviewers(props.conferenceId, file, props.kind)
  })
  event.target.value = ''
}

// 确认提交预检通过的记录
function confirm() {
  return run(async () => {
    // 只发送确认的有效记录，后端仍会重新检查字段、身份和权限。
    const rows = validRows.value.map(({ row_number, values }) => ({ row_number, values }))
    const saved = await importReviewers(props.conferenceId, rows, props.kind)

    // 原预览中的错误行和跳过行继续保留，方便修正文件后重新预检。
    const changed = new Map(saved.rows.map(row => [row.row_number, row]))
    result.value = {
      ...saved,
      rows: result.value.rows.map(row => changed.get(row.row_number) || row),
    }
    confirmed.value = true
    emit('imported')
  })
}
</script>

<template>
  <section aria-label="批量导入审稿人" :aria-busy="busy">
    <!-- 模板下载与填写说明 -->
    <h4>批量导入{{ kind === 'guest' ? '嘉宾' : '审稿人' }}</h4>
    <a :href="`/api/manage/conferences/${conferenceId}/experts/import-template?kind=${kind}`">下载CSV模板</a>
    <p class="form-hint">按模板填写UTF-8 CSV，最多500条、2MB。姓名和邮箱必填。</p>
    <details class="inline-help">
      <summary>模板填写说明</summary>
      <p>
        请替换模板示例后上传。性别可留空，或填写male、female、other、undisclosed。{{ kind === 'guest' ? '嘉宾无需填写审稿容量和关键词；加入审稿人名单需单独操作。' : '关键词按模板填写中英文JSON数组。' }}
      </p>
    </details>

    <!-- CSV 文件选择 -->
    <label for="reviewer-csv">选择CSV并预检</label>
    <input id="reviewer-csv" type="file" accept=".csv,text/csv" :disabled="busy || disabled" @change="preview" />
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>

    <!-- 预检与导入结果明细表 -->
    <template v-if="result">
      <p>
        {{ confirmed ? '导入结果' : '预检结果（尚未保存）' }}：新建 {{ result.created }}，关联 {{ result.linked }}，跳过 {{ result.rows.filter(row => row.action === 'skipped').length }}，失败 {{ result.rows.filter(row => !row.valid).length }}。
      </p>
      <div class="table-scroll" tabindex="0" role="region" aria-label="数据表格">
        <table>
          <thead>
            <tr>
              <th>记录号</th>
              <th>邮箱</th>
              <th>姓名</th>
              <th>处理</th>
              <th>原因</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in result.rows" :key="row.row_number">
              <td>{{ row.row_number }}</td>
              <td>{{ row.values.email }}</td>
              <td>{{ row.values.name }}</td>
              <td>{{ labels[row.action] }}</td>
              <td>{{ row.errors.join('；') }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <button v-if="!confirmed" :disabled="busy || disabled || !validRows.length" @click="confirm">
        确认导入 {{ validRows.length }} 条有效记录
      </button>
      <p v-else class="form-hint">导入完成。失败记录可修正后重新上传，成功记录不会重复导入。</p>
    </template>
  </section>
</template>

<style scoped>
section { margin: 20px 0; }
.table-scroll { overflow-x: auto; margin: 16px 0; }
table { border-collapse: collapse; width: 100%; }
th, td { padding: 8px; border: 1px solid #e3e3e3; text-align: left; overflow-wrap: anywhere; min-width: 60px; }
</style>
