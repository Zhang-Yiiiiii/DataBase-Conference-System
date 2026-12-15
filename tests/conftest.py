from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.helpers.auth import TestEnvironment, create_environment


@pytest.fixture
def environment(tmp_path: Path) -> Iterator[TestEnvironment]:
    """为每项数据库集成测试创建独立环境，测试完成后释放资源。"""
    yield from create_environment(tmp_path)
