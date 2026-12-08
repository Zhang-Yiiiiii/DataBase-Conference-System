import logging
import re
import smtplib
import time
from pathlib import Path
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken

from app.core.database import Database
from app.modules.notifications.repository import EmailTaskRepository
from app.modules.notifications.smtp import SmtpSender


class EmailWorker:
    def __init__(
        self,
        database: Database,
        repository: EmailTaskRepository,
        sender: SmtpSender,
        key_file: Path,
    ) -> None:
        self.database = database
        self.repository = repository
        self.sender = sender
        self.cipher = Fernet(key_file.read_bytes().strip())  # 启动时加载本地 Fernet 对称加密密钥

    def run_once(self) -> bool:
        """恢复超时租约并领取处理一条到期邮件任务，记录投递结果或下次重试时间。

        SMTP 实际发送在数据库事务之外执行，避免外部网络超时长期占用连接或行锁。
        返回 True 表示本轮处理了一条任务；返回 False 表示队列当前为空。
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
        """独立进程常驻循环：持续轮询邮件队列，每轮结束后休眠 5 秒。"""
        while True:
            try:
                self.run_once()
            except Exception as error:
                # 日志仅记录异常类名，防止泄露邮件正文或 SMTP 凭据
                logging.error('邮件任务处理异常：%s', type(error).__name__)
            time.sleep(5)
