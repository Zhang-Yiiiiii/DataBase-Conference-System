// 表单按业务阶段分组，字段名与后端时间配置模型一致
export const timelineGroups = [
  { title: '投稿', fields: [
    ['submission_opens_at', '投稿开始'], ['abstract_due_at', '摘要截止'], ['paper_due_at', '正文截止'],
  ] },
  { title: '评审与讨论', fields: [
    ['review_starts_at', '评审开始'], ['initial_review_due_at', '初审截止'],
    ['rebuttal_starts_at', 'rebuttal 开始'], ['rebuttal_due_at', 'rebuttal 截止'],
    ['reassessment_due_at', '复评截止'],
  ] },
  { title: '结果与定稿', fields: [
    ['decision_publish_at', '结果发布时间'], ['final_due_at', '定稿截止'],
  ] },
  { title: '参会报名', fields: [
    ['registration_opens_at', '报名开始'], ['registration_due_at', '报名截止'],
  ] },
  { title: '会议举办', fields: [['starts_at', '会议开始'], ['ends_at', '会议结束']] },
]

/** 将接口中的带时区时间转换成北京时间输入值，保留到秒。空值显示为空。 */
export function toBeijingInput(value) {
  if (!value) return ''
  const instant = new Date(value)
  if (Number.isNaN(instant.getTime())) throw new Error('时间格式不正确，请重新加载。')
  return new Date(instant.getTime() + 8 * 60 * 60 * 1000).toISOString().slice(0, 19)
}

/**
 * 将输入转成带+08:00的时间；空白转为null。
 * original是加载时的原值，输入未变化时保留原值的精度。
 */
export function fromBeijingInput(value, original = null) {
  if (!value) return null
  const normalized = value.length === 16 ? `${value}:00` : value
  if (original && normalized === toBeijingInput(original)) return original
  return `${normalized}+08:00`
}
