// 所有页面按北京时间显示，避免浏览器所在时区改变截止时间。
const formatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', hour12: false,
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
})

export function formatDateTime(value, fallback = '未设置') {
  return value ? formatter.format(new Date(value)) : fallback
}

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
