"""提供论文评审的评审和定稿期限计算。"""

from datetime import timedelta

# 例外期限设置和实际发布使用相同的最短时长。
MIN_REPLY_TIME = timedelta(hours=48)
MIN_REASSESSMENT_TIME = timedelta(hours=24)
