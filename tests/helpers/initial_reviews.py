from app.modules.reviews.initial_schemas import InitialReviewForm


def complete() -> InitialReviewForm:
    """构造老师表格中的一份完整初审。"""
    return InitialReviewForm(topic_conformity=1,topic_coverage=1,innovation=2,integrality=3,
        literary_presentation=2,technical_depth=3,presentation_english=2,overall_organization=1,
        recommendation='accept',comments='研究问题明确，建议补充对比实验。')
