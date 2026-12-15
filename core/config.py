# config.py
from __future__ import annotations

import re
from collections.abc import Mapping, MutableMapping
from pathlib import Path
from types import MappingProxyType, UnionType
from typing import Any, Union, get_args, get_origin, get_type_hints

from astrbot.api import logger
from astrbot.core.config.astrbot_config import AstrBotConfig
from astrbot.core.star.context import Context
from astrbot.core.utils.astrbot_path import get_astrbot_data_path


class ConfigNode:
    """
    配置节点, 把 dict 变成强类型对象。

    规则：
    - schema 来自子类类型注解
    - 声明字段：读写，写回底层 dict
    - 未声明字段和下划线字段：仅挂载属性，不写回
    - 支持 ConfigNode 多层嵌套（lazy + cache）
    """

    _SCHEMA_CACHE: dict[type, dict[str, type]] = {}
    _FIELDS_CACHE: dict[type, set[str]] = {}

    @classmethod
    def _schema(cls) -> dict[str, type]:
        return cls._SCHEMA_CACHE.setdefault(cls, get_type_hints(cls))

    @classmethod
    def _fields(cls) -> set[str]:
        return cls._FIELDS_CACHE.setdefault(
            cls,
            {k for k in cls._schema() if not k.startswith("_")},
        )

    @staticmethod
    def _is_optional(tp: type) -> bool:
        if get_origin(tp) in (Union, UnionType):
            return type(None) in get_args(tp)
        return False

    def __init__(self, data: MutableMapping[str, Any]):
        object.__setattr__(self, "_data", data)
        object.__setattr__(self, "_children", {})
        for key, tp in self._schema().items():
            if key.startswith("_"):
                continue
            if key in data:
                continue
            if hasattr(self.__class__, key):
                continue
            if self._is_optional(tp):
                continue
            logger.warning(f"[config:{self.__class__.__name__}] 缺少字段: {key}")

    def __getattr__(self, key: str) -> Any:
        if key in self._fields():
            value = self._data.get(key)
            tp = self._schema().get(key)

            if isinstance(tp, type) and issubclass(tp, ConfigNode):
                children: dict[str, ConfigNode] = self.__dict__["_children"]
                if key not in children:
                    if not isinstance(value, MutableMapping):
                        raise TypeError(
                            f"[config:{self.__class__.__name__}] "
                            f"字段 {key} 期望 dict，实际是 {type(value).__name__}"
                        )
                    children[key] = tp(value)
                return children[key]

            return value

        if key in self.__dict__:
            return self.__dict__[key]

        raise AttributeError(key)

    def __setattr__(self, key: str, value: Any) -> None:
        if key in self._fields():
            self._data[key] = value
            return
        object.__setattr__(self, key, value)

    def raw_data(self) -> Mapping[str, Any]:
        """
        底层配置 dict 的只读视图
        """
        return MappingProxyType(self._data)

    def save_config(self) -> None:
        """
        保存配置到磁盘（仅允许在根节点调用）
        """
        if not isinstance(self._data, AstrBotConfig):
            raise RuntimeError(
                f"{self.__class__.__name__}.save_config() 只能在根配置节点上调用"
            )
        self._data.save_config()


# ============ 插件自定义配置 ==================


class PipelineConfig(ConfigNode):
    lock_order: bool
    debug_logging: bool
    steps: list[str]
    llm_steps: list[str]

    def __init__(self, data: MutableMapping[str, Any]):
        data.setdefault("debug_logging", False)
        for key in ("steps", "llm_steps"):
            values = data.get(key)
            if isinstance(values, list):
                normalized = [
                    step
                    for value in values
                    if (step := str(value).split("(", 1)[0].strip()) != "typo"
                ]
                if normalized != values:
                    data[key] = normalized
        super().__init__(data)
        self._steps = list(self.steps)
        self._llm_steps = list(self.llm_steps)

    def is_enabled_step(self, step_name: str) -> bool:
        return step_name in self._steps

    def is_llm_step(self, step_name: str) -> bool:
        return step_name in self._llm_steps


class SummaryConfig(ConfigNode):
    quotes: list[str]
    quotes_files: list[str]


class ErrorConfig(ConfigNode):
    keywords: list[str]
    custom_msg: str
    forward_umo: str


class BlockConfig(ConfigNode):
    timeout: int
    block_reread: bool
    block_words: list[str]


class AtConfig(ConfigNode):
    at_str: bool
    at_prob: float


class CleanConfig(ConfigNode):
    text_threshold: int
    strip_thinking: bool
    bracket: bool
    parenthesis: bool
    emotion_tag: bool
    emoji: bool
    lead: list[str]
    tail: list[str]
    punctuation: str


class ReplaceConfig(ConfigNode):
    words: list[str]
    default_new_word: str


class TTSConfig(ConfigNode):
    group_id: str
    character_id: str
    tts_provider_id: str
    threshold: int
    prob: float


class T2IConfig(ConfigNode):
    threshold: int
    pillowmd_style_dir: str
    auto_page: bool
    clean_cache: bool


class ReplyConfig(ConfigNode):
    threshold: int
    include_at: bool


class ForwardConfig(ConfigNode):
    threshold: int
    node_name: str


class RecallConfig(ConfigNode):
    keywords: list[str]
    delay: int


class QQOfficialConfig(ConfigNode):
    message_format: str
    max_text_segments: int
    max_delay: float
    reply_fallback: str

    def __init__(self, data: MutableMapping[str, Any]):
        for key, value in {
            "message_format": "auto",
            "max_text_segments": 3,
            "max_delay": 1.0,
            "reply_fallback": "text",
        }.items():
            data.setdefault(key, value)
        super().__init__(data)


class SplitConfig(ConfigNode):
    max_length: int
    min_length: int
    char_list: list[str]
    split_regex: str
    split_mode: str
    enable_smart_split: bool
    balanced_split_mode: bool
    max_count: int
    min_segment_length: int
    balanced_split_ratio_min: float
    balanced_split_ratio_max: float
    per_char_delay: float
    delay_scope_str: str
    delay_strategy: str
    linear_base: float
    linear_factor: float
    log_base: float
    log_factor: float
    random_min: float
    random_max: float
    fixed_delay: float
    show_typing: bool
    tail_punc: list[str]
    trim_segment_edge_blank_lines: bool
    clean_before_items: list[str]
    clean_after_items: list[str]
    clean_before_regex: str
    clean_after_regex: str
    image_strategy: str
    face_strategy: str
    other_media_strategy: str

    _DEFAULTS = {
        "min_length": 0,
        "split_mode": "simple",
        "split_regex": r"[。？！?!\n…]+",
        "enable_smart_split": True,
        "balanced_split_mode": True,
        "min_segment_length": 8,
        "balanced_split_ratio_min": 0.4,
        "balanced_split_ratio_max": 0.9,
        "delay_strategy": "legacy",
        "linear_base": 0.5,
        "linear_factor": 0.1,
        "log_base": 0.5,
        "log_factor": 0.8,
        "random_min": 1.0,
        "random_max": 3.0,
        "fixed_delay": 1.5,
        "trim_segment_edge_blank_lines": True,
        "clean_before_items": [],
        "clean_after_items": [],
        "clean_before_regex": "",
        "clean_after_regex": "",
        "image_strategy": "单独",
        "face_strategy": "嵌入",
        "other_media_strategy": "跟随下段",
    }

    def __init__(self, data: MutableMapping[str, Any]):
        super().__init__(data)
        self._apply_defaults()
        # 编译好的拆分正则
        self._split_pattern = self._build_split_pattern()
        self.split_re = re.compile(self._split_pattern)
        self.split_priority = self._build_split_priority()
        # 段尾标点清理正则
        if self.tail_punc:
            chars = re.escape("".join(self.tail_punc))
            self.tail_punc_re = re.compile(f"[{chars}]+$")
        else:
            self.tail_punc_re = None
        self.clean_before_re = self._compile_optional_regex(self.clean_before_regex)
        self.clean_after_re = self._compile_optional_regex(self.clean_after_regex)
        # 停顿时间范围
        try:
            self.min_delay, self.max_delay = map(
                float, self.delay_scope_str.split("~")
            )
        except Exception:
            self.min_delay, self.max_delay = 1, 20

    def _apply_defaults(self) -> None:
        for key, value in self._DEFAULTS.items():
            if getattr(self, key, None) is not None:
                continue
            if isinstance(value, list):
                value = list(value)
            setattr(self, key, value)

    def _build_split_pattern(self) -> str:
        if self.split_mode == "regex":
            return self.split_regex or r"(?!x)x"
        if not self.char_list:
            return r"(?!x)x"
        tokens: list[str] = []
        for ch in self.char_list:
            if ch in ("\\n", "\n"):
                tokens.append(r"\n")
            elif ch == "\\t":
                tokens.append(r"\t")
            elif ch == "\\s":
                tokens.append(r"\s")
            else:
                tokens.append(re.escape(ch))
        return f"(?:{'|'.join(tokens)})+"

    def _build_split_priority(self) -> dict[str, int]:
        priority: dict[str, int] = {}
        for idx, ch in enumerate(self.char_list):
            if ch == "\\n":
                priority.setdefault("\n", idx)
            elif ch == "\\s":
                priority.setdefault(" ", idx)
            else:
                priority.setdefault(ch, idx)
        return priority

    @staticmethod
    def _compile_optional_regex(pattern: str) -> re.Pattern[str] | None:
        if not pattern:
            return None
        try:
            return re.compile(pattern, flags=re.DOTALL)
        except re.error as exc:
            logger.warning(f"[SplitConfig] 正则编译失败，已忽略：{pattern} ({exc})")
            return None


class PluginConfig(ConfigNode):
    pipeline: PipelineConfig
    summary: SummaryConfig
    error: ErrorConfig
    block: BlockConfig
    at: AtConfig
    clean: CleanConfig
    replace: ReplaceConfig
    tts: TTSConfig
    t2i: T2IConfig
    reply: ReplyConfig
    forward: ForwardConfig
    recall: RecallConfig
    split: SplitConfig
    qq_official: QQOfficialConfig

    _plugin_name: str = "astrbot_plugin_outputpro_split"

    def __init__(self, cfg: AstrBotConfig, context: Context):
        migrated_steps = False
        for key in ("steps", "llm_steps"):
            values = cfg.get("pipeline", {}).get(key)
            if isinstance(values, list):
                normalized = [
                    step
                    for value in values
                    if (step := str(value).split("(", 1)[0].strip()) != "typo"
                ]
                if normalized != values:
                    cfg["pipeline"][key] = normalized
                    migrated_steps = True
        if migrated_steps:
            save_config = getattr(cfg, "save_config", None)
            if callable(save_config):
                save_config()
        cfg.setdefault("qq_official", {})
        super().__init__(cfg)
        self.context = context
        self.admins_id: list[str] = context.get_config().get("admins_id", [])
        self.data_dir = Path(get_astrbot_data_path()) / self._plugin_name
