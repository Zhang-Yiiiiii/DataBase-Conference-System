import { requestWithMetadata } from './client.js'

export function getAssignmentPlan(conferenceId) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(conferenceId)}/assignment-plan`)
}

// 发送加载时取得的版本；实际候选和容量由后端重新查询。
export function generateAssignmentPlan(conferenceId, etag) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(conferenceId)}/assignment-plan/generate`, {
    method: 'POST', data: {}, headers: { 'If-Match': etag }, timeoutMs: 120000,
  })
}

export function addAssignmentTask(conferenceId, data, etag) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(conferenceId)}/assignment-plan/tasks`, {
    method: 'POST', data, headers: { 'If-Match': etag },
  })
}

export function removeAssignmentTask(conferenceId, taskId, etag) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(conferenceId)}/assignment-plan/tasks/${encodeURIComponent(taskId)}`, {
    method: 'DELETE', data: {}, headers: { 'If-Match': etag },
  })
}

export function publishAssignmentPlan(conferenceId, etag) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(conferenceId)}/assignment-plan/publish`, {
    method: 'POST', data: {}, headers: { 'If-Match': etag }, timeoutMs: 120000,
  })
}
