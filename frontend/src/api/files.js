import { request } from './client.js'

// 上传个人照片，返回的编号在保存个人资料时关联
export function uploadProfilePhoto(file) {
  const data = new FormData()
  data.append('file', file)
  return request('/me/files/photo', { method: 'POST', data })
}
