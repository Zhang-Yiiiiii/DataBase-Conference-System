from tests.helpers.auth import TestEnvironment
from tests.helpers.conference_timeline import full_timeline, prepare


def prepare_publication(environment: TestEnvironment) -> tuple[int, dict[str, str], str]:
    """填好基本资料、时间和主办单位，返回可发布的会议及请求头、单位编号。"""
    _, client, _, _ = environment
    conference_id, headers = prepare(environment)
    base = f"/api/manage/conferences/{conference_id}"
    headers["If-Match"] = client.get(base).headers["etag"]
    result = client.put(base, headers=headers, json={
        "name": "公开会议", "introduction": "会议介绍", "call_for_papers": "征文主题",
        "writing_requirements": "写作要求", "venue": "广州",
    })
    assert result.status_code == 200
    headers["If-Match"] = result.headers["etag"]
    result = client.put(base + "/timeline", headers=headers, json=full_timeline())
    assert result.status_code == 200
    headers["If-Match"] = result.headers["etag"]
    result = client.post(base + "/organizations", headers=headers, json={
        "name": "测试大学", "organization_type": "host", "website_url": "https://example.com",
    })
    assert result.status_code == 201
    headers["If-Match"] = result.headers["etag"]
    return conference_id, headers, result.json()["items"][0]["id"]
