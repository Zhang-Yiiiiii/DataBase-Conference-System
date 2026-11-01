// 数值按老师评审表的选项顺序保存；不同问题的数值不表示统一分数。
export const reviewDimensions = [
  ['topic_conformity', '主题符合程度', ['非常符合会议主题', '较符合会议主题', '不太符合会议主题']],
  ['topic_coverage', '主题覆盖情况', ['全面且均衡', '重要内容缺失或讨论不足', '某些部分强调过度']],
  ['innovation', '创新性', ['高度创新', '有充分创新', '略有创新', '缺乏新意']],
  ['integrality', '完整性', ['较差', '一般', '良好', '优秀']],
  ['literary_presentation', '文字可读性', ['完全易懂', '大部分易懂', '部分易懂', '难以理解']],
  ['technical_depth', '技术深度', ['较浅', '适合非专业人员', '适合该领域具有一般知识的人员', '仅适合专家']],
  ['presentation_english', '表达与英语', ['满意', '需要改进', '较差']],
  ['overall_organization', '整体组织', ['满意', '可以改进', '较差']],
]
export const recommendations = [
  ['strong_accept', '强烈录用'], ['accept', '录用'], ['weak_accept', '倾向录用'],
  ['weak_reject', '倾向拒绝'], ['reject', '拒绝'], ['strong_reject', '强烈拒绝'],
]
export const rejectionReasons = [
  ['reject_quality', '质量或创新性不足'], ['reject_rewrite', '需要大幅重写，建议重新投稿'],
  ['reject_topic', '不符合会议主题，建议投至其他会议'],
]
export const reviewStatusLabels = { not_started: '未填写', draft: '已暂存', submitted: '已提交' }
