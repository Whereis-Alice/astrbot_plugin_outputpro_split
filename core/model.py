from collections import OrderedDict, deque
from dataclasses import dataclass
from enum import Enum
from time import monotonic
from typing import Any

from astrbot.core.message.components import BaseMessageComponent
from astrbot.core.platform.astr_message_event import AstrMessageEvent
from pydantic import BaseModel, Field

REPLY_EVENT_SEQUENCE_EXTRA = "_outputpro_split_reply_event_sequence"


class GroupState(BaseModel):
    gid: str
    """群号"""
    last_active_at: float = Field(default_factory=monotonic, exclude=True)
    bot_msgs: deque = Field(default_factory=lambda: deque(maxlen=5))
    """Bot消息缓存"""
    msg_queue: deque[str] = Field(default_factory=lambda: deque(maxlen=20))
    """最近的用户消息 ID，仅用于诊断和兼容回退判断"""
    reply_message_seq: int = 0
    """群内用户消息序号，用于跨并发回复计算插嘴数量"""
    message_sequences: OrderedDict[str, int] = Field(default_factory=OrderedDict)
    reply_last_sequences: OrderedDict[str, int] = Field(default_factory=OrderedDict)
    reply_handled_msg_ids: deque[str] = Field(
        default_factory=lambda: deque(maxlen=20),
    )
    """已经插入引用的原消息 ID，避免同一事件重复引用"""
    name_to_qq: OrderedDict[str, str] = Field(default_factory=lambda: OrderedDict())
    """昵称 -> QQ"""

    def record_reply_message(self, msg_id: str) -> int:
        """记录一条用户消息并返回其序号。"""
        if msg_id and msg_id in self.message_sequences:
            return self.message_sequences[msg_id]
        self.reply_message_seq += 1
        self.msg_queue.append(msg_id)
        if msg_id:
            self.message_sequences[msg_id] = self.reply_message_seq
            if len(self.message_sequences) > 200:
                self.message_sequences.popitem(last=False)
        return self.reply_message_seq

    def mark_reply_handled(self, msg_id: str, sequence: int | None = None) -> bool:
        """标记消息已引用；返回 False 表示此前已经处理过。"""
        self.reply_last_sequences[msg_id] = self.reply_message_seq if sequence is None else sequence
        self.reply_last_sequences.move_to_end(msg_id)
        if len(self.reply_last_sequences) > 200:
            self.reply_last_sequences.popitem(last=False)
        if msg_id in self.reply_handled_msg_ids:
            return False
        self.reply_handled_msg_ids.append(msg_id)
        return True


class StateManager:
    """内存状态管理"""

    _groups: dict[str | tuple[str, str, str], GroupState] = {}
    _last_cleanup_at: float = 0.0
    _idle_ttl_seconds: float = 86400
    _cleanup_interval_seconds: float = 300

    @classmethod
    def _get_or_create(
        cls, key: str | tuple[str, str, str], group_id: str
    ) -> GroupState:
        now = monotonic()
        if now - cls._last_cleanup_at >= cls._cleanup_interval_seconds:
            stale_keys = [
                old_key
                for old_key, state in cls._groups.items()
                if now - state.last_active_at >= cls._idle_ttl_seconds
            ]
            for old_key in stale_keys:
                cls._groups.pop(old_key, None)
            cls._last_cleanup_at = now

        state = cls._groups.get(key)
        if state is None:
            state = cls._groups[key] = GroupState(gid=group_id)
        state.last_active_at = now
        return state

    @classmethod
    def get_event_group(cls, event: AstrMessageEvent) -> GroupState:
        group_id = str(event.get_group_id() or "")
        target = f"group:{group_id}" if group_id else f"private:{event.get_sender_id()}"
        key = (str(event.get_platform_id()), str(event.get_self_id()), target)
        return cls._get_or_create(key, group_id)

    @classmethod
    def get_group(cls, gid: str) -> GroupState:
        return cls._get_or_create(gid, gid)


@dataclass
class OutContext:
    """输出消息上下文"""

    event: AstrMessageEvent
    chain: list[BaseMessageComponent]
    is_llm: bool
    plain: str
    gid: str
    uid: str
    bid: str
    group: GroupState
    timestamp: int
    reply_sequence: int | None = None
    reply_include_at: bool | None = None



class StepName(str, Enum):
    SUMMARY = "summary"
    ERROR = "error"
    BLOCK = "block"
    AT = "at"
    CLEAN = "clean"
    REPLACE = "replace"
    TTS = "tts"
    T2I = "t2i"
    REPLY = "reply"
    FORWARD = "forward"
    RECALL = "recall"
    SPLIT = "split"


@dataclass(slots=True)
class StepResult:
    ok: bool = True
    """步骤是否成功"""
    abort: bool = False
    """是否需要中断处理"""
    msg: str | None = None
    """附加消息"""
    data: Any | None = None
    """携带的上下文信息"""
