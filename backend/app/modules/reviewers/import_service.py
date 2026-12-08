import csv
import json
from typing import Literal
from app.modules.program.service import ProgramService
from app.modules.program.schemas import GuestAdded
from app.modules.reviewers.schemas import ReviewerAdded
from collections import Counter
from io import StringIO

import psycopg2
from pydantic import ValidationError

from app.core.errors import BusinessError
from app.modules.reviewers.schemas import ExpertImportRow, ExpertImportResultRow, ExpertImportResult, ReviewerImportData
from app.modules.reviewers.service import ReviewerService

COLUMNS = ('email', 'name', 'gender', 'institution', 'department', 'postal_code', 'address', 'homepage', 'biography', 'review_capacity', 'keywords_json')
MAX_BYTES = 2 * 1024 * 1024


class ExpertImportService:
    def __init__(self, reviewers: ReviewerService, program: ProgramService | None = None) -> None:
        self.reviewers = reviewers
        self.program = program

    def require_admin(self, conference_id: int, operator_id: int) -> None:
        """预览和确认都检查会议管理权限，预览不写数据库。"""
        with self.reviewers.database.transaction() as connection:
            self.reviewers.conferences.require_admin(connection, conference_id, operator_id)

    @staticmethod
    def template() -> bytes:
        """生成带BOM的UTF-8 CSV模板，交给csv模块处理JSON内引号。"""
        output = StringIO(newline='')
        writer = csv.writer(output)

        # 写入表头和一条示例数据（keywords_json 用 JSON 字符串表示中英文关键词列表）
        writer.writerow(COLUMNS)
        writer.writerow(['expert@example.com', '张老师', 'undisclosed', '某大学', '计算机学院', '510000', '', '', '', '3',
                         json.dumps([{'keyword_zh': '数据库', 'keyword_en': 'Database'}], ensure_ascii=False)])

        # 使用 utf-8-sig（带 BOM），防止 Windows 下用 Excel 打开中文乱码
        return output.getvalue().encode('utf-8-sig')

    @staticmethod
    def parse(content: bytes) -> list[ExpertImportRow]:
        """解析 UTF-8 / UTF-8 BOM 格式的专家导入 CSV（限 2MB、500 条），保留原始字段。

        Args:
            content: 上传 CSV 文件的原始字节内容。

        Returns:
            按逻辑行号（表头为 1，首条数据为 2）封装的 ExpertImportRow 列表。

        Raises:
            BusinessError: 文件为空/超限、表头缺失或含未知列、行数超 500 或 CSV 语法错误(422)时抛出。
        """
        # 1. 校验文件体积（不能为空，且不超过 2MB）
        if not content or len(content) > MAX_BYTES:
            raise BusinessError('IMPORT_SIZE_INVALID', 'CSV不能为空且不能超过2MB', 422)

        try:
            # 2. 按 UTF-8（兼容 BOM）解析表头，确保包含必填列且无重复/未知列
            reader = csv.DictReader(StringIO(content.decode('utf-8-sig'), newline=''), strict=True)
            headers = reader.fieldnames
            if not headers or len(set(headers)) != len(headers) or not {'email', 'name'}.issubset(headers) or set(headers) - set(COLUMNS):
                raise BusinessError('IMPORT_COLUMNS_INVALID', '表头须包含email和name，其他列请参照模板，不能重复或使用未知列名', 422)

            # 3. 逐行读取数据（第 1 行为表头，数据行号从 2 到 501，最多 500 条）
            rows: list[ExpertImportRow] = []
            for number, values in enumerate(reader, start=2):
                if number > 501:
                    raise BusinessError('IMPORT_TOO_MANY_ROWS', '每次最多导入500条记录', 422)
                # DictReader 将超出表头列数的多余单元格归入 None 键，说明引号或逗号格式有误
                if None in values:
                    raise BusinessError('IMPORT_CSV_INVALID', f'第{number}条记录的列数超过表头，请检查CSV引号', 422)
                rows.append(ExpertImportRow(row_number=number, values={key: value or '' for key, value in values.items()}))

            if not rows:
                raise BusinessError('IMPORT_EMPTY', 'CSV没有数据记录', 422)
            return rows
        except (UnicodeError, csv.Error):
            raise BusinessError('IMPORT_CSV_INVALID', '请使用UTF-8 CSV文件，并检查字段引号格式', 422) from None

    @staticmethod
    def validate_row(row: ExpertImportRow) -> ReviewerImportData:
        """转换容量和关键词JSON，其他字段交给既有模型校验。"""
        # 1. 拦截模板外未知列，并去除所有原始字段首尾空白
        if set(row.values) - set(COLUMNS):
            raise ValueError('存在模板以外的列')
        values: dict[str, object] = {key: value.strip() for key, value in row.values.items()}

        # 2. 解析可评审关键词（JSON 字符串 -> 列表）与可审篇数（默认 0）
        keywords = str(values.pop('keywords_json', '')).strip()
        values['keywords'] = json.loads(keywords) if keywords else []

        capacity = str(values.get('review_capacity', '')).strip()
        if capacity and (not capacity.isascii() or not capacity.isdecimal()):
            raise ValueError('review_capacity须为非负整数')
        values['review_capacity'] = int(capacity) if capacity else 0

        # 3. 选填文本留空时统一转为 None，再交由 Pydantic 模型完成全部字段校验
        for field in ('gender', 'postal_code', 'address', 'homepage', 'biography'):
            if values.get(field) == '':
                values[field] = None
        return ReviewerImportData.model_validate(values)

    def process(self, conference_id: int, operator_id: int, rows: list[ExpertImportRow], confirm: bool = False,
                kind: Literal['reviewer', 'guest'] = 'reviewer') -> ExpertImportResult:
        """执行专家批量导入的预检或确认写入（确认时逐行独立事务，单行失败不影响其余行）。

        Args:
            conference_id: 目标会议编号。
            operator_id: 当前操作的会议管理员用户编号。
            rows: 待处理的专家原始行列表（确认时会重新全量校验，不信任前端预检结果）。
            confirm: False 为只读预检；True 为正式写入账号、身份与邮件任务。
            kind: 导入身份类型（reviewer 或 guest）。

        Returns:
            包含逐行结果及 created/linked/skipped/failed 汇总计数的 ExpertImportResult。

        Raises:
            BusinessError: 当前用户无该会议管理权限(403)时抛出。
        """
        # 1. 先校验当前操作人是否具备本会议管理员权限
        self.require_admin(conference_id, operator_id)

        # 2. 预先统计同批次内邮箱与行号出现次数，防止文件内重复导致冲突
        emails = Counter(row.values.get('email', '').strip().lower() for row in rows)
        numbers = Counter(row.row_number for row in rows)
        results: list[ExpertImportResultRow] = []

        # 3. 逐行校验并执行（预检只读不落库，确认导入则每行各自独立事务）
        for row in rows:
            result = ExpertImportResultRow(**row.model_dump(), valid=False, action='failed')
            try:
                # 3.1 校验单行字段格式以及同文件内邮箱/行号是否重复
                data = self.validate_row(row)
                if emails[row.values.get('email', '').strip().lower()] > 1:
                    raise ValueError('文件内邮箱重复，请修正后重新预检')
                if numbers[row.row_number] > 1:
                    raise ValueError('记录行号重复')

                # 3.2 按 confirm 分支：正式写入 vs 只读预检
                if confirm:
                    # 复用单条添加服务，保证每行开户、身份与邮件在同一事务提交
                    saved: ReviewerAdded | GuestAdded
                    if kind == 'guest':
                        assert self.program is not None
                        saved = self.program.add_guest(conference_id, operator_id, data)
                    else:
                        saved = self.reviewers.add(conference_id, operator_id, data)
                    result.action = 'created' if saved.account_created else 'linked' if saved.membership_created else 'skipped'
                else:
                    # 预检模式仅查询最新账号与身份状态，不写入数据库
                    with self.reviewers.database.transaction() as connection:
                        user = self.reviewers.auth.repository.find_by_email(connection, str(data.email))
                        if kind == 'guest':
                            assert self.program is not None
                            existing = None
                            exists = user is not None and any(item.user_id == str(user['id']) for item in self.program.repository.guests(connection, conference_id))
                        else:
                            existing = self.reviewers.repository.find(connection, conference_id, user['id']) if user else None
                            exists = existing is not None
                    result.action = 'skipped' if exists else 'linked' if user else 'created'

                result.valid = True

            # 3.3 捕获本行校验或落库异常，仅标记当前行失败，继续处理后续行
            except ValidationError as error:
                result.errors = [f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in error.errors(include_input=False)]
            except (ValueError, TypeError):
                result.errors = ['字段格式、重复邮箱或行号不正确，请检查容量、keywords_json及记录内容']
                # 常见格式错误用明确原因提示，不把原始数据写入日志。
                if emails[row.values.get('email', '').strip().lower()] > 1:
                    result.errors = ['文件内邮箱重复，请修正后重新预检']
            except BusinessError as error:
                result.errors = [error.message]
            except (psycopg2.Error, OSError):
                result.errors = ['本行保存失败，请稍后重试']

            results.append(result)

        # 4. 汇总各动作计数并返回完整逐行结果
        return ExpertImportResult(
            rows=results,
            created=sum(row.action == 'created' for row in results),
            linked=sum(row.action == 'linked' for row in results),
            skipped=sum(row.action == 'skipped' for row in results),
            failed=sum(row.action == 'failed' for row in results),
        )
