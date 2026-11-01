import { request } from './client.js'

export function getSchedule(conferenceId, managed = false) {
  return request(`${managed ? '/manage' : ''}/conferences/${conferenceId}/schedule-events`)
}
export function saveEvent(conferenceId, data, eventId = '', etag = '') {
  return request(`/manage/conferences/${conferenceId}/schedule-events${eventId ? `/${eventId}` : ''}`, {
    method: eventId ? 'PUT' : 'POST', data, headers: eventId ? { 'If-Match': etag } : {},
  })
}
export function deleteEvent(conferenceId, eventId, etag) {
  return request(`/manage/conferences/${conferenceId}/schedule-events/${eventId}`, {
    method: 'DELETE', data: {}, headers: { 'If-Match': etag },
  })
}
