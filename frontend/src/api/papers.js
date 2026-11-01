import { request, requestWithMetadata } from './client.js'

// 提交完整登记表单，身份由登录Cookie确定
export function registerPaper(conferenceId, data) {
  return requestWithMetadata(`/conferences/${encodeURIComponent(conferenceId)}/papers`, { method: 'POST', data })
}

export function listMyPapers(page = 1) {
  return request(`/me/papers?${new URLSearchParams({ page, page_size: 10 })}`)
}

export function getMyPaper(id) {
  return requestWithMetadata(`/papers/${encodeURIComponent(id)}`)
}

// 删除和撤稿都携带确认页面的版本；删除发送空JSON以沿用写接口的来源检查。
export function deletePaper(id, etag) {
  return request(`/papers/${encodeURIComponent(id)}`, { method: 'DELETE', data: {}, headers: { 'If-Match': etag } })
}

export function withdrawPaper(id, reason, etag) {
  return requestWithMetadata(`/papers/${encodeURIComponent(id)}/withdrawal`, { method: 'POST', data: { reason }, headers: { 'If-Match': etag } })
}

// 修改时携带读取详情时取得的版本，防止旧页面覆盖新内容
export function updatePaper(id, data, etag) {
  return requestWithMetadata(`/papers/${encodeURIComponent(id)}`, { method: 'PUT', data, headers: { 'If-Match': etag } })
}

// 文件单独上传，返回编号后随论文表单保存关联
export function uploadPaperFile(conferenceId, purpose, file, paperId = null) {
  const query = new URLSearchParams({ purpose })
  if (paperId) query.set('paper_id', paperId)
  const data = new FormData()
  data.append('file', file)
  return request(`/conferences/${encodeURIComponent(conferenceId)}/paper-files?${query}`, { method: 'POST', data })
}
