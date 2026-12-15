from app.modules.reviewers.schemas import ReviewerCreate


def form(email: str = 'expert@example.com') -> ReviewerCreate:
    """生成添加审稿人的基本表单。"""
    return ReviewerCreate(email=email, name='专家姓名', institution='测试大学', department='计算机学院')
