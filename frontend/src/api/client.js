// 在内存中保存当前会话的 CSRF 校验值，退出登录时清空
let csrfToken = ''

// 更新校验值，token 为空时清除已有值
export function setCsrfToken(token) {
  csrfToken = token || ''
}

/**
 * 请求后端接口，返回 { data, etag }，供页面读取资料及版本。
 * @param {string} path 接口路径，不包含统一的 /api 前缀
 * @param {object} options 请求选项：method 为方法，data 为请求体，headers 为额外请求头
 * timeoutMs默认15秒，批量预检和导入按处理量单独延长等待。
 */
export async function requestWithMetadata(path, { method = 'GET', data, headers: extraHeaders = {}, timeoutMs = 15000 } = {}) {
  const headers = { ...extraHeaders }
  const multipart = data instanceof FormData
  if (method !== 'GET') {
    // 上传时由浏览器填写multipart边界，CSRF检查仍然保留
    if (!multipart) headers['Content-Type'] = 'application/json'
    if (csrfToken) headers['X-CSRF-Token'] = csrfToken
  }
  const response = await fetch(`/api${path}`, {
    method,
    headers,
    // 同源请求由浏览器自动携带登录 Cookie
    credentials: 'same-origin',
    cache: 'no-store',
    body: data === undefined ? undefined : multipart ? data : JSON.stringify(data),
    signal: AbortSignal.timeout(timeoutMs),
  })
  if (response.status === 204) return { data: null, etag: response.headers.get('ETag') }
  const result = await response.json()
  if (!response.ok) {
    const error = new Error(result.message || '请求失败，请稍后重试')
    // 页面根据状态码处理登录失效，根据 retryAfter 显示重发倒计时
    error.status = response.status
    error.code = result.code
    error.retryAfter = Number(response.headers.get('Retry-After')) || 0
    throw error
  }
  return { data: result, etag: response.headers.get('ETag') }
}

/**
 * 请求接口并只返回响应数据。
 * path 和 options 与 requestWithMetadata 相同，用于不需要读取版本的接口。
 */
export async function request(path, options = {}) {
  const result = await requestWithMetadata(path, options)
  return result.data
}
