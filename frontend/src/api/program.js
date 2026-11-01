import { request } from './client.js'

// 管理和公开页面使用同一组资源名称，后端分别检查访问权限。
export function listProgram(conferenceId, kind, managed = true) {
  return request(`${managed ? '/manage' : ''}/conferences/${conferenceId}/${kind}`)
}
export function saveProgram(conferenceId, kind, data, id = '', etag = '') {
  return request(`/manage/conferences/${conferenceId}/${kind}${id ? `/${id}` : ''}`, {
    method: id ? 'PUT' : 'POST', data, headers: id ? { 'If-Match': etag } : {},
  })
}
export function deleteProgram(conferenceId, kind, id, etag = '') {
  return request(`/manage/conferences/${conferenceId}/${kind}/${id}`, {
    method: 'DELETE', data: {}, headers: etag ? { 'If-Match': etag } : {},
  })
}
export function getGuests(conferenceId, page = 1, q = '') {
  return request(`/manage/conferences/${conferenceId}/guests?${new URLSearchParams({ page, page_size: 100, q })}`)
}
export function uploadSlides(conferenceId, file) {
  const data = new FormData()
  data.append('file', file)
  return request(`/manage/conferences/${conferenceId}/files/slides`, { method: 'POST', data })
}
export function myGuestConferences() { return request('/me/guest-conferences') }
export function joinReviewer(conferenceId, data) {
  return request(`/conferences/${conferenceId}/me/reviewer`, { method: 'POST', data })
}
