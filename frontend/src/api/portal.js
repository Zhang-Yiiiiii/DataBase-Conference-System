import { request, requestWithMetadata } from './client.js'

// 先上传Logo，取得编号后随单位资料一起保存
export function uploadOrganizationLogo(id, file) {
  const data = new FormData()
  data.append('file', file)
  return request(`/manage/conferences/${encodeURIComponent(id)}/files/logo`, { method: 'POST', data })
}

// 取得发布检查结果和当前会议版本
export function getPublication(id) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(id)}/publication`)
}

// published表示目标公开状态，etag为管理员检查资料时的版本
export function setPublication(id, published, etag) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(id)}/publication`, {
    method: 'POST', data: { is_published: published }, headers: { 'If-Match': etag },
  })
}

export function getOrganizations(id) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(id)}/organizations`)
}

// organizationId为空表示新增；有编号时只修改对应单位
export function saveOrganization(id, data, etag, organizationId = '') {
  const path = `/manage/conferences/${encodeURIComponent(id)}/organizations`
  return requestWithMetadata(organizationId ? `${path}/${encodeURIComponent(organizationId)}` : path, {
    method: organizationId ? 'PUT' : 'POST', data, headers: { 'If-Match': etag },
  })
}

export function deleteOrganization(id, organizationId, etag) {
  return requestWithMetadata(`/manage/conferences/${encodeURIComponent(id)}/organizations/${encodeURIComponent(organizationId)}`, {
    method: 'DELETE', data: {}, headers: { 'If-Match': etag },
  })
}

// 公开接口无需登录，分页显示已发布的会议
export function listPublicConferences(page = 1) {
  return request(`/conferences?${new URLSearchParams({ page, page_size: 10 })}`)
}

export function getPublicConference(id) {
  return request(`/conferences/${encodeURIComponent(id)}`)
}
