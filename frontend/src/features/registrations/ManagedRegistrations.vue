<script setup>
import { ref, onMounted } from 'vue'
import { listRegistrations, exportRegistrations } from '../../api/registrations.js'
import RegistrationEditor from './RegistrationEditor.vue'

// 组件属性与事件
const props = defineProps({
  conferenceId: { type: String, required: true },
})
const emit = defineEmits(['busy', 'close', 'session-expired'])

// 报名名单分页结果、筛选条件与页面状态
const result = ref({ items: [], total: 0, active_count: 0, page: 1 })
const status = ref('')        // 下拉框当前选择的状态
const appliedStatus = ref('') // 最近一次查询已生效的状态，用于导出保持一致
const editing = ref('')       // 当前正在代改的用户编号
const busy = ref(false)
const error = ref('')

/** 名单和导出共用已应用的状态筛选；download为true时下载当前筛选的全部记录。 */
async function run(page = 1, download = false) {
  if (busy.value) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  try {
    if (download) {
      const blob = await exportRegistrations(props.conferenceId, appliedStatus.value)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `参会报名-${props.conferenceId}.csv`
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000) // 延迟释放临时下载链接
    } else {
      result.value = await listRegistrations(page, props.conferenceId, status.value)
      appliedStatus.value = status.value
    }
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '读取名单失败。'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

// 同步子编辑器的忙碌状态
function setBusy(value) {
  busy.value = value
  emit('busy', value)
}

// 关闭代改编辑器后刷新当前页名单
function closeEditor() {
  editing.value = ''
  run(result.value.page)
}

// 组件挂载后加载第一页报名名单
onMounted(() => run())
</script>

<template>
  <section class="registration-management" aria-label="参会报名管理">
    <!-- 标题、错误提示与关闭入口 -->
    <h3>参会报名管理</h3>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <button class="secondary" :disabled="busy" @click="emit('close')">关闭报名管理</button>

    <!-- 报名名单筛选、表格与分页 -->
    <template v-if="!editing">
      <label>
        报名状态
        <select v-model="status" :disabled="busy">
          <option value="">全部</option>
          <option value="active">有效</option>
          <option value="cancelled">已取消</option>
        </select>
      </label>
      <button :disabled="busy" @click="run()">查询</button>
      <button class="secondary" :disabled="busy" @click="run(1, true)">导出当前查询名单</button>
      <p>有效报名 {{ result.active_count }} 人 · 当前筛选 {{ result.total }} 条</p>

      <!-- 报名数据表格 -->
      <div class="table-wrap" tabindex="0" role="region" aria-label="数据表格">
        <table>
          <thead>
            <tr>
              <th>姓名</th>
              <th>邮箱 / 电话</th>
              <th>单位</th>
              <th>参会日期</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in result.items" :key="item.user_id">
              <td>{{ item.name }}</td>
              <td>{{ item.email }}<br />{{ item.phone }}</td>
              <td>{{ item.institution }}<br />{{ item.department }}</td>
              <td>{{ item.attendance_start_date }}<br />{{ item.attendance_end_date }}</td>
              <td>{{ item.status === 'active' ? '有效' : '已取消' }}</td>
              <td>
                <button class="secondary" :disabled="busy" @click="editing = item.user_id">查看与代改</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="!result.total">没有符合条件的报名。</p>

      <!-- 分页控制 -->
      <button class="secondary" :disabled="busy || result.page <= 1" @click="run(result.page - 1)">上一页</button>
      <span>第 {{ result.page }} 页</span>
      <button class="secondary" :disabled="busy || result.page * 10 >= result.total" @click="run(result.page + 1)">下一页</button>
    </template>

    <!-- 管理员代改参会资料子视图 -->
    <RegistrationEditor
      v-if="editing"
      :key="editing"
      :conference-id="conferenceId"
      :user-id="editing"
      @busy="setBusy"
      @close="closeEditor"
      @session-expired="emit('session-expired')"
    />
  </section>
</template>
<style scoped>
.registration-management { margin-top: 20px; padding: 16px; border: 1px solid #e3e3e3; border-radius: 3px; }button,select { margin: 6px; }select { padding: 8px; }.table-wrap { overflow-x: auto; }table { width: 100%; border-collapse: collapse; }th,td { text-align: left; padding: 10px; border-bottom: 1px solid #e3e3e3; }
</style>
