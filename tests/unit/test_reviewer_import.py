import pytest

from app.core.errors import BusinessError
from app.modules.reviewers.import_service import ExpertImportService


@pytest.mark.parametrize('content', [b'', b'\xff\xfe', b'email,name,name\na,b,c', b'unknown,name\na,b',
                                    b'email,name\na,b,c', b'x' * (2 * 1024 * 1024 + 1),
                                    b'email,name\n' + b'a@example.com,A\n' * 501],
                         ids=['empty','encoding','duplicate-columns','missing-email','extra-cell','large-file','too-many-rows'])
def test_csv_boundaries(content: bytes) -> None:
    with pytest.raises(BusinessError):
        ExpertImportService.parse(content)


def test_500_rows_allowed() -> None:
    assert len(ExpertImportService.parse(b'email,name\n' + b'a@example.com,A\n' * 500)) == 500
