// 用个人资料预填本人及单位，页面临时标识不作为数据库编号
export function createPaperForm(profile) {
  return {
    paper_type: 'research', title_zh: '', title_en: '', abstract_zh: '', abstract_en: '',
    keywords: Array.from({ length: 3 }, () => ({ keyword_zh: '', keyword_en: '' })),
    affiliations: [{ client_key: 'unit-1', institution: profile.institution || '', department: profile.department || '', postal_code: profile.postal_code || '' }],
    authors: [{ key: 'author-1', name: profile.name || '', pinyin: '', email: profile.email,
      is_co_first: false, corresponding_order: 1, affiliation_keys: ['unit-1'] }],
  }
}

// 将持久详情转换为独立编辑表单，保留已有作者/单位ID并建立表单单位标识
export function editPaperForm(paper) {
  return {
    paper_type: paper.paper_type, title_zh: paper.title_zh, title_en: paper.title_en,
    abstract_zh: paper.abstract_zh, abstract_en: paper.abstract_en,
    keywords: paper.keywords.map(keyword => ({ ...keyword })),
    affiliations: paper.affiliations.map(unit => ({ ...unit, client_key: `existing-unit-${unit.id}` })),
    authors: paper.authors.map(({ affiliation_ids, ...author }) => ({ ...author, key: `existing-author-${author.id}`,
      affiliation_keys: affiliation_ids.map(id => `existing-unit-${id}`) })),
    body_file_id: paper.body_file_id, attachment_file_ids: [...paper.attachment_file_ids],
  }
}

// 从当前展示顺序生成署名次序，移除仅供Vue使用的作者key
export function registrationPayload(form) {
  return {
    ...form,
    authors: form.authors.map(({ key, ...author }, index) => ({
      ...author, author_order: index + 1,
      corresponding_order: author.corresponding_order === '' ? null : author.corresponding_order,
    })),
  }
}

export function formatPaperDate(value) {
  if (!value) return '未设置'
  return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
}

export const paperTypes = { research: '研究论文', review: '综述论文', application: '应用论文' }
