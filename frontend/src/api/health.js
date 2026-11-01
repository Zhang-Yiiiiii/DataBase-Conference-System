export async function getHealth() {
  // 查询服务状态
  const response = await fetch('/api/health', {
    cache: 'no-store',
    signal: AbortSignal.timeout(10000),
  })
  const result = await response.json()
  if (!response.ok || result.status !== 'ok') {
    throw new Error('服务暂时不可用，请稍后重试。')
  }
  return result
}
