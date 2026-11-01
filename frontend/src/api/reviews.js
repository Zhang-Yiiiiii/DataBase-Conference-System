import { request, requestWithMetadata } from './client.js'

export function getReassessment(taskId) { return requestWithMetadata(`/review-tasks/${taskId}/reassessment`) }
export function saveReassessment(taskId, data, etag) {
  return requestWithMetadata(`/review-tasks/${taskId}/reassessment`, { method: 'PUT', data, headers: { 'If-Match': etag } })
}
export function getDecision(paperId, conferenceId = '') {
  return requestWithMetadata(`${conferenceId ? `/manage/conferences/${conferenceId}` : ''}/papers/${paperId}/decision`)
}
export function confirmDecision(conferenceId, paperId, data, etag) {
  return requestWithMetadata(`/manage/conferences/${conferenceId}/papers/${paperId}/decision`, { method: 'PUT', data, headers: { 'If-Match': etag } })
}
export function exitAcceptedPaper(conferenceId, paperId, reason, etag) {
  return requestWithMetadata(`/manage/conferences/${conferenceId}/papers/${paperId}/exit`, { method: 'POST', data: { reason }, headers: { 'If-Match': etag } })
}

export function getPaperDeadlines(conferenceId, paperId) {
  return requestWithMetadata(`/manage/conferences/${conferenceId}/papers/${paperId}/deadlines`)
}
export function savePaperDeadlines(conferenceId, paperId, data, etag) {
  return requestWithMetadata(`/manage/conferences/${conferenceId}/papers/${paperId}/deadlines`, {
    method: 'PUT', data, headers: { 'If-Match': etag },
  })
}
export function extendReviewTask(conferenceId, taskId, data, etag) {
  return requestWithMetadata(`/manage/conferences/${conferenceId}/review-tasks/${taskId}/extension`, {
    method: 'PUT', data, headers: { 'If-Match': etag },
  })
}

export function getPaperReviews(paperId, conferenceId = '') {
  return request(`${conferenceId ? `/manage/conferences/${conferenceId}` : ''}/papers/${paperId}/reviews`)
}
export function getDiscussion(taskId, page = 1) {
  return request(`/review-tasks/${taskId}/replies?page=${page}&page_size=20`)
}
export function postReply(taskId, content) {
  return request(`/review-tasks/${taskId}/replies`, { method: 'POST', data: { content } })
}

export function getInitialReview(taskId) {
  return requestWithMetadata(`/review-tasks/${taskId}/initial-review`)
}
export function saveInitialReview(taskId, form, etag, submit = false) {
  return requestWithMetadata(`/review-tasks/${taskId}/initial-review${submit ? '/submit' : ''}`, {
    method: submit ? 'POST' : 'PUT', data: form, headers: { 'If-Match': etag },
  })
}

// 工作台只查询当前会话的任务，用户编号由后端取得。
export function listReviewTasks(page = 1) {
  return request(`/me/review-tasks?page=${page}&page_size=10`)
}
export function getReviewPaper(taskId) {
  return request(`/review-tasks/${taskId}/paper`)
}
export function reviewFileUrl(taskId, fileId, download = false) {
  return `/api/review-tasks/${taskId}/files/${fileId}/content?disposition=${download ? 'attachment' : 'inline'}`
}
export function listNotifications(page = 1) {
  return request(`/me/notifications?page=${page}&page_size=10`)
}
export function readNotification(messageId) {
  return request(`/me/notifications/${messageId}/read`, { method: 'POST', data: {} })
}
