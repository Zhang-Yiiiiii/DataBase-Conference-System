import { request, requestWithMetadata } from './client.js'

function path(conferenceId, userId = '') {
  return userId ? `/manage/conferences/${conferenceId}/registrations/${userId}` : `/conferences/${conferenceId}/me/registration`
}
export function getRegistration(conferenceId, userId = '') {
  return requestWithMetadata(path(conferenceId, userId))
}
export function saveRegistration(conferenceId, data, etag, userId = '') {
  return requestWithMetadata(path(conferenceId, userId), { method: 'PUT', data, headers: { 'If-Match': etag } })
}
export function cancelRegistration(conferenceId, etag) {
  return request(path(conferenceId), { method: 'DELETE', data: {}, headers: { 'If-Match': etag } })
}
export function listRegistrations(page = 1, conferenceId = '', status = '') {
  return request(`${conferenceId ? `/manage/conferences/${conferenceId}/registrations` : '/me/registrations'}?page=${page}&page_size=10&status=${status}`)
}
/** CSV下载单独读取文件响应，错误仍按后端统一错误格式提示。 */
export async function exportRegistrations(conferenceId, status) {
  const response = await fetch(`/api/manage/conferences/${conferenceId}/registrations/export?status=${status}`, {
    credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(30000),
  })
  if (!response.ok) {
    const body = await response.json()
    const error = new Error(body.message || '导出失败')
    error.status = response.status
    throw error
  }
  return response.blob()
}
