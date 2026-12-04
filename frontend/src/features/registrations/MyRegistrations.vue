<script setup>
import RefreshButton from '../../components/RefreshButton.vue'
import { ref, onMounted } from 'vue'
import { listPublicConferences } from '../../api/portal.js'
import { listRegistrations } from '../../api/registrations.js'
import RegistrationEditor from './RegistrationEditor.vue'

const props = defineProps({ conferenceId: { type: String, default: '' }, profile: { type: Object, required: true }, disabled: Boolean })
const emit = defineEmits(['busy', 'session-expired'])
const conferences = ref({ items: [], total: 0, page: 1 }), registrations = ref({ items: [], total: 0, page: 1 })
const chosen = ref(''), editing = ref(''), busy = ref(false), error = ref('')

/** 本人报名与公开会议各自分页；加载后保留当前选择。 */
async function load(kind = 'mine', page = 1) {
  if (busy.value) return
  busy.value = true; emit('busy', true); error.value = ''
  try {
    if (kind === 'public') conferences.value = await listPublicConferences(page)
    else registrations.value = await listRegistrations(page)
  } catch (failure) {
    if (failure.status === 401) emit('session-expired')
    error.value = failure.message || '读取报名信息失败。'
  } finally { busy.value = false; emit('busy', false) }
}
function setBusy(value) { busy.value = value; emit('busy', value) }
function close() { editing.value = ''; load('mine', registrations.value.page) }
onMounted(async () => { await load(); await load('public'); if (props.conferenceId) editing.value = props.conferenceId })
</script>

<template>
  <section class="registrations" aria-label="我的参会报名">
    <h2>我的参会报名</h2>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <template v-if="!editing">
      <div class="refresh-heading"><label for="registration-conference">选择公开会议</label><RefreshButton label="刷新会议" :busy="busy" :disabled="busy || disabled" @click="load('public', conferences.page)" /></div><select id="registration-conference" v-model="chosen" :disabled="busy || disabled"><option value="">请选择会议</option><option v-for="item in conferences.items" :key="item.id" :value="item.id">{{ item.name }}</option></select>
      <div class="actions"><button :disabled="busy || disabled || !chosen" @click="editing = chosen">查看报名表</button>
      <button v-if="conferences.total > 10" class="secondary" :disabled="busy || disabled || conferences.page <= 1" @click="load('public', conferences.page - 1)">上一页会议</button>
      <button v-if="conferences.total > 10" class="secondary" :disabled="busy || disabled || conferences.page * 10 >= conferences.total" @click="load('public', conferences.page + 1)">下一页会议</button></div>

      <div class="refresh-heading"><h3>已有报名</h3><RefreshButton label="刷新报名" :busy="busy" :disabled="busy || disabled" @click="load('mine', registrations.page)" /></div>
      <ul><li v-for="item in registrations.items" :key="item.conference_id">{{ item.conference_name }} · <span class="status-badge" :class="item.status === 'active' ? 'published' : 'muted'">{{ item.status === 'active' ? '有效' : '已取消' }}</span> · {{ item.attendance_start_date }} 至 {{ item.attendance_end_date }}
        <button class="secondary" :disabled="busy || disabled" @click="editing = item.conference_id">查看与修改</button>
      </li></ul><p v-if="!registrations.total">暂无参会报名。</p>
      <div v-if="registrations.total > 10" class="actions"><span>共 {{ registrations.total }} 条 · 第 {{ registrations.page }} 页</span>
      <button class="secondary" :disabled="busy || disabled || registrations.page <= 1" @click="load('mine', registrations.page - 1)">上一页</button>
      <button class="secondary" :disabled="busy || disabled || registrations.page * 10 >= registrations.total" @click="load('mine', registrations.page + 1)">下一页</button></div>
    </template>
    <RegistrationEditor v-if="editing" :key="editing" :conference-id="editing" :profile="profile" @busy="setBusy" @close="close" @session-expired="emit('session-expired')" />
  </section>
</template>
<style scoped>
.registrations { margin-top: 0; }button { margin: 6px; }select { padding: 8px; max-width: 100%; }li { margin: 12px 0; }
</style>
