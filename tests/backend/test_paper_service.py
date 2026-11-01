from datetime import datetime
from typing import Literal

import pytest

from app.core.errors import BusinessError
from app.modules.conferences.schemas import ConferenceTimeline
from app.modules.papers.service import PaperService
from app.modules.papers.schemas import PaperCreate
from app.modules.users.types import ProfileRecord
from test_paper_schemas import registration


def submitter() -> ProfileRecord:
    """必填资料齐全，职称填无，性别选择不透露，选填资料留空。"""
    return {
        'id': 7, 'email': 'zhang@example.com', 'name': '张三', 'gender': 'undisclosed',
        'education': '本科', 'professional_title': '无', 'phone': '13800000000',
        'institution': '大学', 'department': '学院', 'postal_code': '510006',
        'address': None, 'homepage': None, 'biography': None, 'photo_file_id': None,
        'updated_at': datetime.fromisoformat('2026-10-31T00:00:00+00:00'),
    }


def test_submitter_identity_mapping() -> None:
    """允许选填资料留空及未注册合作者，仅返回本人映射，不依赖姓名匹配。"""
    user = submitter()
    data = registration().model_dump()
    data['authors'][0]['name'] = '张三的署名'
    data['authors'].append({**data['authors'][0], 'email': 'unregistered@example.com',
                            'author_order': 2, 'corresponding_order': None})
    assert PaperService.validate_submitter(user, PaperCreate.model_validate(data)) == {'zhang@example.com': 7}


@pytest.mark.parametrize(('field', 'label'), [
    ('name', '姓名'), ('gender', '性别'), ('education', '学历'), ('professional_title', '职称'),
    ('phone', '电话'), ('institution', '工作单位'), ('department', '二级单位'), ('postal_code', '邮编'),
])
def test_required_submitter_fields(
    field: Literal['name', 'gender', 'education', 'professional_title', 'phone', 'institution', 'department', 'postal_code'],
    label: str,
) -> None:
    """逐项检查缺失资料，并在提示中指出要补充的字段。"""
    user = submitter()
    user[field] = None
    with pytest.raises(BusinessError) as caught:
        PaperService.validate_submitter(user, registration())
    assert caught.value.code == 'PROFILE_INCOMPLETE'
    assert label in caught.value.message


def test_blank_profile_and_missing_submitter() -> None:
    """空白内容视为缺失，姓名相同但邮箱不同也不算提交人已署名。"""
    user = submitter()
    user['phone'] = '   '
    with pytest.raises(BusinessError) as caught:
        PaperService.validate_submitter(user, registration())
    assert caught.value.code == 'PROFILE_INCOMPLETE'
    user = submitter()
    user['email'] = 'another@example.com'
    with pytest.raises(BusinessError) as caught:
        PaperService.validate_submitter(user, registration())
    assert caught.value.code == 'SUBMITTER_NOT_AUTHOR'
    with pytest.raises(BusinessError) as caught:
        PaperService.validate_submitter(None, registration())
    assert caught.value.code == 'USER_NOT_FOUND'


def conference() -> ConferenceTimeline:
    """构造北京时间11月1日8点开放、11月2日8点停止登记的会议。"""
    return ConferenceTimeline.model_validate({
        'id': '1', 'name': '测试会议', 'is_published': True,
        'published_at': '2026-10-31T00:00:00Z', 'updated_at': '2026-10-31T00:00:00Z',
        'submission_opens_at': '2026-11-01T08:00:00+08:00',
        'abstract_due_at': '2026-11-02T08:00:00+08:00',
        'paper_due_at': '2026-11-03T08:00:00+08:00',
    })


@pytest.mark.parametrize(('time', 'error_code'), [
    ('2026-11-01T07:59:59+08:00', 'SUBMISSION_NOT_STARTED'),
    ('2026-11-01T08:00:00+08:00', None),
    ('2026-11-02T07:59:59.999999+08:00', None),
    ('2026-11-02T08:00:00+08:00', 'REGISTRATION_CLOSED'),
    ('2026-11-02T08:00:01+08:00', 'REGISTRATION_CLOSED'),
    ('2026-11-01T00:00:00+00:00', None),
    ('2026-11-02T00:00:00+00:00', 'REGISTRATION_CLOSED'),
])
def test_registration_window_boundaries(time: str, error_code: str | None) -> None:
    """验证开始和截止边界、时区换算，正文截止未到也不能新增登记。"""
    if error_code is None:
        PaperService.validate_registration_window(conference(), datetime.fromisoformat(time))
    else:
        with pytest.raises(BusinessError) as caught:
            PaperService.validate_registration_window(conference(), datetime.fromisoformat(time))
        assert caught.value.code == error_code


@pytest.mark.parametrize('field', ['is_published', 'submission_opens_at', 'abstract_due_at'])
def test_registration_unavailable(field: str) -> None:
    """未公开及缺少时间配置时拒绝登记。"""
    current = conference().model_copy(update={field: False if field == 'is_published' else None})
    with pytest.raises(BusinessError) as caught:
        PaperService.validate_registration_window(current, datetime.fromisoformat('2026-11-01T12:00:00+08:00'))
    assert caught.value.code == ('CONFERENCE_NOT_PUBLIC' if field == 'is_published' else 'SUBMISSION_TIME_NOT_CONFIGURED')
