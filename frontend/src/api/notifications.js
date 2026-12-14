import { request } from './client.js'

export function listNotifications(page = 1) {
  return request(`/me/notifications?page=${page}&page_size=10`)
}
export function readNotification(messageId) {
  return request(`/me/notifications/${messageId}/read`, { method: 'POST', data: {} })
}
