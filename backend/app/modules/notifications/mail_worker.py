"""提供站内消息与业务邮件的后台邮件投递。"""

import logging
import re
import smtplib
import time
from pathlib import Path
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken

from app.core.database import Database
from app.modules.notifications.mail_repository import EmailTaskRepository
from app.modules.notifications.mail_smtp import SmtpSender


class EmailWorker:
    """领取并投递业务邮件，记录投递结果和重试安排。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        sender: 邮件使用的发件人地址。
        cipher: 加密或解密待投递邮件正文的对象。
    """
    def __init__(
        self,
        database: Database,
        repository: EmailTaskRepository,
        sender: SmtpSender,
        key_file: Path,
    ) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
            sender: 邮件使用的发件人地址。
            key_file: 保存邮件正文加密密钥的文件路径。
        """
        self.database = database
        self.repository = repository
        self.sender = sender
        self.cipher = Fernet(key_file.read_bytes().strip())  # 启动时加载本地 Fernet 对称加密密钥

    def run_once(self) -> bool:
        """处理一项到期邮件任务并记录本轮投递结果。

        返回 True 表示处理了任务，返回 False 表示当前没有到期任务。

        Returns:
            处理一项到期任务时返回 True，暂时无任务时返回 False。
        """
        # 1. 短事务：回收崩溃进程留下的过期租约与过期密文，并原子领取一条待发任务
        with self.database.transaction() as connection:
            self.repository.recover(connection)
            task = self.repository.claim(connection)
        if task is None:
            return False

        # 2. 按 event_key 类型核对对应业务是否仍然有效（如论文是否已撤稿、初始密码是否已过期）
        match = re.fullmatch(r'initial-password:(\d+):[0-9a-f]{32}', task['event_key'])
        reset_match = re.fullmatch(r'password-reset:(\d+):([0-9a-f]{64})', task['event_key'])
        open_match = re.fullmatch(r'task-open:(\d+)', task['event_key'])
        rebuttal_match = re.fullmatch(r'rebuttal-open:(\d+)', task['event_key'])
        decision_match = re.fullmatch(r'decision-published:(\d+)', task['event_key'])
        final_match = re.fullmatch(r'final-returned:(\d+)', task['event_key'])

        with self.database.transaction() as connection:
            valid = False
            if match is not None:
                valid = self.repository.is_current(connection, task, int(match[1]))
            elif reset_match is not None:
                valid = self.repository.is_reset_current(connection, task, int(reset_match[1]), reset_match[2])
            elif open_match is not None:
                valid = self.repository.is_open_task_current(connection, task, int(open_match[1]))
            elif rebuttal_match is not None:
                valid = self.repository.is_rebuttal_current(connection, task, int(rebuttal_match[1]))
            elif decision_match is not None:
                valid = self.repository.is_decision_current(connection, task, int(decision_match[1]))
            elif final_match is not None:
                valid = self.repository.is_final_return_current(connection, task, int(final_match[1]))

            # 业务已失效时直接取消任务并清空密文，避免发出过时的无效通知
            if not valid:
                self.repository.finish(connection, task, 'cancelled', '邮件对应业务已失效')
                return True

        # 3. 事务外执行 Fernet 解密与 SMTP 网络投递，不长时间占用数据库连接
        status: Literal['sent', 'failed', 'uncertain'] = 'sent'
        error: str | None = None
        retry_seconds: int | None = None
        try:
            body = self.cipher.decrypt(bytes(task['payload_ciphertext'])).decode('utf-8')
            self.sender.send(task['recipient_email'], task['subject'], body, task['id'])
        except (InvalidToken, UnicodeError):
            status, error = 'failed', '邮件内容无法解密，请检查密钥和任务'
        except (TimeoutError, smtplib.SMTPServerDisconnected):
            # 网络中断时无法确认远端是否已收信，标记 uncertain 供后续按固定 Message-ID 重试
            status, error = 'uncertain', '邮件连接中断或超时，投递结果待确认'
        except smtplib.SMTPException:
            status, error = 'failed', '邮件服务器拒绝本次发送'
        except OSError:
            status, error = 'uncertain', '邮件连接中断或超时，投递结果待确认'

        # 4. 退避重试：失败后依次等待 1min / 5min / 15min / 1h，累计最多尝试 5 次
        if status != 'sent' and task['attempt_count'] < 5:
            retry_seconds = (60, 300, 900, 3600)[task['attempt_count'] - 1]

        # 5. 短事务回写投递结果（若成功则同时清除密文）；若状态已被并发修改则记录告警
        with self.database.transaction() as connection:
            updated = self.repository.finish(connection, task, status, error, retry_seconds)

        if updated:
            logging.info('邮件任务 %s：%s', task['id'], status)
        else:
            logging.warning('邮件任务 %s 的状态已改变，本次结果未覆盖', task['id'])
        return True

    def run_forever(self) -> None:
        """持续处理到期邮件并记录投递结果，直到进程停止。"""
        while True:
            try:
                self.run_once()
            except Exception as error:
                # 日志仅记录异常类名，防止泄露邮件正文或 SMTP 凭据
                logging.error('邮件任务处理异常：%s', type(error).__name__)
            time.sleep(5)
