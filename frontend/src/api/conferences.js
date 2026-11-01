import { request, requestWithMetadata } from './client.js'

// 读取时间线和会议的当前编辑版本
export function getConferenceTimeline(id) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(id)}/timeline`)
}

// data包含全部时间字段，清空的时间传null；etag用于检查并发修改
export function updateConferenceTimeline(id, data, etag) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(id)}/timeline`, {
    method: 'PUT', data, headers: { 'If-Match': etag },
  })
}

// 读取会议基本资料及响应头中的编辑版本
export function getConferenceDetails(id) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(id)}`)
}

// data为基本资料表单，etag为加载资料时取得的版本
export function updateConferenceDetails(id, data, etag) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(id)}`, {
    method: 'PUT', data, headers: { 'If-Match': etag },
  })
}

// 查询当前登录用户负责的会议，page为从1开始的页码
export function listMyConferences(page = 1) {
  const query = new URLSearchParams({ page, page_size: 10 })
  return request(`/me/conferences?${query}`)
}

// 按关键词和页码查询可选择的管理员，每页显示10人
export function searchUsers(keyword, page) {
  const query = new URLSearchParams({ q: keyword, page, page_size: 10 })
  return request(`/platform/users?${query}`)
}

// name为会议名称，adminIds为选中的用户编号列表
export function createConference(name, adminIds) {
  return request('/platform/conferences', {
    method: 'POST', data: { name, admin_user_ids: adminIds },
  })
}
