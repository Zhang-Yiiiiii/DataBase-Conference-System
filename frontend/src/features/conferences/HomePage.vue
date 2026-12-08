<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { collectPages } from '../../api/catalog.js'
import { myGuestConferences } from '../../api/program.js'

// 组件属性与基础状态
const props = defineProps({
  session: Object,
  directory: Boolean,
  query: { type: String, default: '' },
})

const conferences = ref([])
const mine = ref([])
const error = ref('')
const personalError = ref('')
const loading = ref(true)
const expanded = ref(false)
const page = ref(1)
const now = ref(Date.now()) // 定时刷新，用于判断当前是否处于征稿窗口

let generation = 0 // 防止账号切换后旧请求结果覆盖新状态
let timer

// 计算属性：按搜索词与模式筛选并排序会议，同时切片分页
const matching = computed(() =>
  conferences.value
    .filter(item => {
      const matches = item.name.toLocaleLowerCase().includes(props.query.trim().toLocaleLowerCase())
      return matches && (props.directory || (Date.parse(item.submission_opens_at) <= now.value && now.value < Date.parse(item.abstract_due_at)))
    })
    .sort((a, b) =>
      props.directory
        ? Number(b.id) - Number(a.id)
        : Date.parse(a.abstract_due_at) - Date.parse(b.abstract_due_at),
    ),
)

const visible = computed(() => matching.value.slice((page.value - 1) * 10, page.value * 10))

// 搜索词或目录模式切换时回到第一页
watch(() => [props.query, props.directory], () => {
  page.value = 1
})

// 公开日期统一按北京时间显示。
function date(value) {
  return value
    ? new Date(value).toLocaleString('zh-CN', {
        timeZone: 'Asia/Shanghai',
        hour12: false,
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
      })
    : '待公布'
}

// 会议列表同时供首页征稿筛选和全站搜索使用。
async function loadPublic() {
  loading.value = true
  error.value = ''
  try {
    conferences.value = await collectPages('/conferences')
  } catch (failure) {
    error.value = failure.message || '读取会议失败，请重试。'
  } finally {
    loading.value = false
  }
}

/** 合并同一会议的身份；账号改变后丢弃上一账号的请求结果。 */
async function loadMine() {
  const current = ++generation
  mine.value = []
  personalError.value = ''
  if (!props.session || props.session.must_change_password) return

  const sources = [
    ['/me/papers', '作者工作台', 'papers'],
    ['/me/reviewer-conferences', '审稿工作台', 'reviews'],
    ['/me/conferences', '会议管理', 'manage'],
  ]
  const results = await Promise.allSettled([
    ...sources.map(([path]) => collectPages(path)),
    myGuestConferences(),
  ])
  if (current !== generation) return

  // 按会议 ID 归并同一用户在各角色下的工作台入口
  const grouped = new Map()
  results.forEach((result, index) => {
    if (result.status === 'rejected') {
      personalError.value = '部分会议入口未能加载，请重试。'
      return
    }
    for (const item of result.value) {
      const id = String(item.conference_id || item.id)
      if (!grouped.has(id)) {
        grouped.set(id, { id, name: item.conference_name || item.name, roles: [] })
      }
      const role = index === 3 ? ['嘉宾资料', 'guest'] : sources[index].slice(1)
      const entry = grouped.get(id)
      if (!entry.roles.some(existing => existing.path === role[1])) {
        entry.roles.push({ label: role[0], path: role[1] })
      }
    }
  })
  mine.value = [...grouped.values()]
}

// 生命周期与账号监听
watch(() => props.session?.user_id, loadMine, { immediate: true })

onMounted(() => {
  loadPublic()
  timer = setInterval(() => {
    now.value = Date.now()
  }, 30000)
})

onUnmounted(() => {
  generation++
  clearInterval(timer)
})
</script>

<template>
  <div :class="directory ? 'directory-page' : 'home-columns'">
    <!-- 左侧：我的会议工作台入口（仅首页展示） -->
    <section v-if="!directory" aria-label="我的会议">
      <h1 class="column-title">我的会议</h1>
      <p v-if="!session" class="empty-state">
        <a href="#login">登录账号</a>，查看参与的会议和工作台。
      </p>
      <p v-else-if="session.must_change_password">
        <a href="#profile">设置个人密码</a>后进入工作台。
      </p>
      <p v-if="personalError" role="alert">
        {{ personalError }} <button class="text-button" @click="loadMine">重试</button>
      </p>

      <ul class="entrance-list">
        <li v-for="conference in (expanded ? mine : mine.slice(0, 5))" :key="conference.id">
          <a class="conference-title" :href="`#${conference.roles[0].path}/${conference.id}`">{{ conference.name }}</a>
          <div class="role-links">
            <a
              v-for="role in conference.roles"
              :key="role.path"
              :href="`#${role.path}/${conference.id}`"
            >{{ role.label }}</a>
          </div>
        </li>
      </ul>

      <p v-if="session && !session.must_change_password && !mine.length && !personalError" class="form-hint">
        参与会议后，对应的工作台将显示在这里。
      </p>
      <p v-if="mine.length > 5">
        <button class="text-button" @click="expanded = !expanded">
          {{ expanded ? '收起会议' : '查看全部参与会议 →' }}
        </button>
      </p>

      <!-- 常用个人入口与平台管理入口 -->
      <p class="more-links">
        <a href="#papers">我的全部投稿</a><a href="#registrations">参会报名</a>
      </p>
      <p v-if="session?.is_platform_admin">
        <a href="#platform">平台会议管理</a>
      </p>
    </section>

    <!-- 右侧 / 目录页：正在征稿或全站会议列表 -->
    <section aria-label="会议列表">
      <h1 class="column-title">{{ directory ? (query ? '会议搜索' : '会议列表') : '正在征稿' }}</h1>
      <p v-if="query" class="form-hint">“{{ query }}” · {{ matching.length }} 场会议</p>
      <p v-if="loading" role="status" class="form-hint">正在加载会议…</p>
      <p v-if="error" role="alert" class="form-error">
        {{ error }} <button @click="loadPublic">重试</button>
      </p>

      <ul class="entrance-list">
        <li v-for="conference in visible" :key="conference.id">
          <a class="conference-title" :href="`#conference/${conference.id}`">{{ conference.name }}</a>
          <p class="deadline">
            摘要截止：{{ date(conference.abstract_due_at) }}<br>正文截止：{{ date(conference.paper_due_at) }}
          </p>
        </li>
      </ul>

      <p v-if="!loading && !error && !matching.length" class="form-hint">
        {{ directory ? '没有符合条件的会议。' : '暂无正在接受新论文登记的会议。' }}
      </p>

      <!-- 分页控制 -->
      <div v-if="matching.length > 10" class="actions">
        <button class="secondary" :disabled="page <= 1" @click="page--">上一页</button>
        <span>第 {{ page }} 页</span>
        <button class="secondary" :disabled="page * 10 >= matching.length" @click="page++">下一页</button>
      </div>
      <p v-if="!directory">
        <a href="#conferences">查看全部会议 →</a>
      </p>
    </section>
  </div>
</template>
