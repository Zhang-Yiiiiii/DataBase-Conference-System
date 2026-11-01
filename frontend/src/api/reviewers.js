import { request, requestWithMetadata } from './client.js'

export function listReviewers(conferenceId, page = 1) {
  return request(`/manage/conferences/${encodeURIComponent(conferenceId)}/reviewers?${new URLSearchParams({ page, page_size: 10 })}`)
}

export function addReviewer(conferenceId, data) {
  return request(`/manage/conferences/${encodeURIComponent(conferenceId)}/reviewers`, { method: 'POST', data })
}

export function listReviewerConferences(page = 1) {
  return request(`/me/reviewer-conferences?${new URLSearchParams({ page, page_size: 10 })}`)
}

export function getReviewerProfile(conferenceId) {
  return requestWithMetadata(`/conferences/${encodeURIComponent(conferenceId)}/me/reviewer`)
}

export function updateReviewerProfile(conferenceId, data, etag) {
  return requestWithMetadata(`/conferences/${encodeURIComponent(conferenceId)}/me/reviewer`, { method: 'PUT', data, headers: { 'If-Match': etag } })
}

export function getManagedReviewerProfile(conferenceId, userId) {
  return request(`/manage/conferences/${encodeURIComponent(conferenceId)}/reviewers/${encodeURIComponent(userId)}`)
}

export function previewReviewers(conferenceId, file, kind = 'reviewer') {
  const data = new FormData()
  data.append('kind', kind)
  data.append('file', file)
  return request(`/manage/conferences/${encodeURIComponent(conferenceId)}/experts/import-preview`, { method: 'POST', data, timeoutMs: 120000 })
}

export function importReviewers(conferenceId, rows, kind = 'reviewer') {
  return request(`/manage/conferences/${encodeURIComponent(conferenceId)}/experts/import`, { method: 'POST', data: { kind, rows }, timeoutMs: 300000 })
}
