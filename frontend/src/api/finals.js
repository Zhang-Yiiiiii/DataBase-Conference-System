import { request } from './client.js'

// 定稿入口按作者和会议管理员区分，权限由后端检查。
export function getFinal(paperId, conferenceId = '') {
  return request(`${conferenceId ? `/manage/conferences/${conferenceId}` : ''}/papers/${paperId}/final`)
}
export function submitFinal(paperId, data) {
  return request(`/papers/${paperId}/final`, { method: 'PUT', data })
}
export function checkFinal(conferenceId, paperId, data) {
  return request(`/manage/conferences/${conferenceId}/papers/${paperId}/final/checks`, { method: 'POST', data })
}
export function uploadFinalFile(paperId, purpose, file) {
  const data = new FormData()
  data.append('file', file)
  return request(`/papers/${paperId}/final/files?purpose=${purpose}`, { method: 'POST', data, timeoutMs: 60000 })
}
