import hashlib
from psycopg2.extensions import connection as DatabaseConnection
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.conferences.repository import ConferenceRepository
from app.modules.conferences.schemas import ConferenceTimeline
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.schedule.repository import ScheduleRepository
from app.modules.schedule.schemas import ScheduleForm, ScheduleEvent, ScheduleList, PublicEvent


class ScheduleService:
    def __init__(self, database: Database, repository: ScheduleRepository) -> None:
        self.database = database
        self.repository = repository
        self.conferences = ConferenceRepository()
        self.permissions = DiscussionRepository()

    def lock_conference(self, connection: DatabaseConnection, conference_id: int, user_id: int) -> ConferenceTimeline:
        """先锁会议再检查管理身份，所有日程写入共用这把锁。"""
        conference = self.conferences.get_timeline(connection,conference_id,for_update=True)
        if conference is None or not self.permissions.is_admin(connection,conference_id,user_id):
            raise BusinessError('CONFERENCE_NOT_FOUND','会议不存在或无管理权限',404)
        return conference

    @staticmethod
    def version(event: ScheduleEvent, conference: ConferenceTimeline) -> str:
        """以日程内容和会议时间生成ETag，旧页面不能覆盖新安排。"""
        content = event.model_dump_json(exclude={'etag'})+conference.model_dump_json()
        return '"'+hashlib.sha256(content.encode()).hexdigest()+'"'

    def list_managed(self, conference_id: int, user_id: int) -> ScheduleList:
        """管理员读取全部安排及报告选项。"""
        with self.database.transaction() as connection:
            conference = self.lock_conference(connection,conference_id,user_id)
            events = self.repository.events(connection,conference_id)
            for event in events:
                event.etag = self.version(event,conference)
            return ScheduleList(items=events,talks=self.repository.talks(connection,conference_id),
                                conference_starts_at=conference.starts_at,conference_ends_at=conference.ends_at)

    def find(self, connection: DatabaseConnection, conference_id: int, event_id: int) -> ScheduleEvent:
        """限定会议查找活动，跨会议编号按不存在处理。"""
        event = next((item for item in self.repository.events(connection,conference_id) if item.id == str(event_id)),None)
        if event is None:
            raise BusinessError('SCHEDULE_NOT_FOUND','日程不存在',404)
        return event

    def read(self, conference_id: int, user_id: int, event_id: int) -> ScheduleEvent:
        """读取活动及版本，用于编辑。"""
        with self.database.transaction() as connection:
            conference = self.lock_conference(connection,conference_id,user_id)
            event = self.find(connection,conference_id,event_id)
            event.etag = self.version(event,conference)
            return event

    def save(self, conference_id: int, user_id: int, form: ScheduleForm, event_id: int | None = None,
             expected_etag: str | None = None) -> ScheduleEvent:
        """在会议行锁内完成时间范围、报告状态及地点/嘉宾时间冲突校验并保存日程。

        Args:
            conference_id: 目标会议编号。
            user_id: 当前操作的会议管理员用户编号。
            form: 日程活动表单（普通活动或关联主题报告）。
            event_id: 修改已有日程时传入编号；新增时传 None。
            expected_etag: 修改时必传的乐观锁版本。

        Returns:
            保存后的最新 ScheduleEvent（附带新 ETag）。

        Raises:
            BusinessError: 无权限或日程不存在(404)、版本冲突/报告重复排期/地点或嘉宾时间冲突(409)、
                时间超出会议举办期或所属报告未发布(422)时抛出。
        """
        with self.database.transaction() as connection:
            # 所有日程写入统一先锁会议，保证并发排期冲突检查串行化
            conference = self.lock_conference(connection,conference_id,user_id)
            if event_id is not None:
                current = self.find(connection,conference_id,event_id)
                if expected_etag != self.version(current,conference):
                    raise BusinessError('SCHEDULE_VERSION_CONFLICT','日程或会议安排已变化，请重新加载',409)
            if conference.starts_at is None or conference.ends_at is None or not conference.starts_at <= form.starts_at < form.ends_at <= conference.ends_at:
                raise BusinessError('SCHEDULE_OUT_OF_RANGE','活动时间必须位于会议举办时间内',422)
            speaker_id = None
            if form.talk_id:
                talk = next((item for item in self.repository.talks(connection,conference_id) if item.id == form.talk_id),None)
                if talk is None:
                    raise BusinessError('TALK_NOT_FOUND','报告不存在或不属于本会议',422)
                if form.is_published and not talk.can_publish:
                    raise BusinessError('TALK_NOT_PUBLISHED','公开日程前请先发布所属专题和报告',422)
                speaker_id = talk.speaker_id
                # 同一主题报告只允许安排一条日程记录
                if any(item.talk_id == form.talk_id and item.id != str(event_id) for item in self.repository.events(connection,conference_id)):
                    raise BusinessError('TALK_ALREADY_SCHEDULED','该报告已有日程，请修改原安排',409)
            # 校验同地点或同主讲嘉宾是否存在时间段重叠
            conflicts = self.repository.conflicts(connection,conference_id,form,speaker_id,event_id or 0)
            if conflicts:
                raise BusinessError('SCHEDULE_TIME_CONFLICT','地点或嘉宾时间与以下活动冲突：'+'、'.join(conflicts),409)
            saved_id = self.repository.save(connection,conference_id,form,event_id)
            result = self.find(connection,conference_id,saved_id)
            result.etag = self.version(result,conference)
            return result

    def delete(self, conference_id: int, user_id: int, event_id: int, expected_etag: str) -> None:
        """按最新版本删除活动，释放其占用时间。"""
        with self.database.transaction() as connection:
            conference = self.lock_conference(connection,conference_id,user_id)
            event = self.find(connection,conference_id,event_id)
            if expected_etag != self.version(event,conference):
                raise BusinessError('SCHEDULE_VERSION_CONFLICT','日程已变化，请重新加载后删除',409)
            self.repository.delete(connection,conference_id,event_id)

    def public(self, conference_id: int, event_id: int | None = None) -> list[PublicEvent]:
        """访客只能读取已发布会议及满足专题、报告公开条件的日程。"""
        with self.database.transaction() as connection:
            conference = self.conferences.get_timeline(connection,conference_id)
            if conference is None or not conference.is_published:
                raise BusinessError('CONFERENCE_NOT_FOUND','会议不存在或未发布',404)
            events = [item for item in self.repository.events(connection,conference_id) if item.publicly_visible and (event_id is None or item.id == str(event_id))]
            if event_id is not None and not events:
                raise BusinessError('SCHEDULE_NOT_FOUND','日程不存在或未发布',404)
            return [PublicEvent.model_validate({name:getattr(item,name) for name in PublicEvent.model_fields}) for item in events]
