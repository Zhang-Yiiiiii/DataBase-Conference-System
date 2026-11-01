import { computed, ref } from 'vue'

// hash记录当前入口，刷新和浏览器前进、后退都可以恢复页面。
const address = ref(window.location.hash.slice(1) || 'home')
window.addEventListener('hashchange', () => {
  address.value = window.location.hash.slice(1) || 'home'
  window.scrollTo({ top: 0 })
})
export const route = computed(() => {
  const [path, query = ''] = address.value.split('?')
  const [page, id = ''] = path.split('/')
  return { page: page.startsWith('reset_token=') ? 'login' : page, id, query: new URLSearchParams(query) }
})
export function navigate(path) { window.location.hash = path }
