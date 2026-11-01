import { request } from './client.js'

/** 合并现有分页接口，供课程规模下的会议汇总使用；权限由后端检查。 */
export async function collectPages(path) {
  const items = []
  for (let page = 1; ; page++) {
    const result = await request(`${path}?${new URLSearchParams({ page, page_size: 100 })}`)
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) return items
  }
}

/** 先按会议筛选再分页，避免只过滤当前页而遗漏其他页的数据。 */
export async function conferencePage(path, conferenceId, page = 1) {
  const items = (await collectPages(path)).filter(item => String(item.conference_id) === String(conferenceId))
  return { items: items.slice((page - 1) * 10, page * 10), total: items.length, page, page_size: 10 }
}
