import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from astrbot.api.message_components import Plain

from core.config import PluginConfig
from core.model import OutContext, StateManager
from core.step.clean import CleanStep


def make_context(text: str) -> tuple[CleanStep, OutContext]:
    schema = json.loads(
        (Path(__file__).parents[1] / "_conf_schema.json").read_text(encoding="utf-8")
    )
    data = {
        section: {key: value["default"] for key, value in node["items"].items()}
        for section, node in schema.items()
    }
    config = PluginConfig(data, SimpleNamespace(get_config=dict))
    config.clean.bracket = False
    config.clean.parenthesis = False
    config.clean.emotion_tag = False
    config.clean.emoji = False
    config.clean.lead = []
    config.clean.tail = []
    config.clean.punctuation = ""
    event = SimpleNamespace(get_platform_name=lambda: "aiocqhttp")
    ctx = OutContext(
        event=event,
        chain=[Plain(text=text)],
        is_llm=True,
        plain=text,
        gid="",
        uid="",
        bid="",
        group=StateManager.get_group("clean-test"),
        timestamp=0,
    )
    return CleanStep(config), ctx


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "答案<think>隐藏内容<thinking>嵌套内容</thinking>仍隐藏</think>：42",
            "答案：42",
        ),
        (
            "A<think>secret1<think>secret2</think>secret3</think>B",
            "AB",
        ),
        ("A<think><think>inner</think>outer-still-hidden", "A"),
        ("答案 <reasoning>未闭合的隐藏内容", "答案 "),
        ("答案</think>仍可见", "答案</think>仍可见"),
        ("答案<think/>仍可见", "答案仍可见"),
    ],
)
def test_strip_thinking_blocks_handles_nested_and_malformed_tags(source, expected):
    async def scenario():
        step, ctx = make_context(source)
        result = await step.handle(ctx)
        assert result.ok
        assert ctx.chain[0].text == expected

    asyncio.run(scenario())


def test_strip_thinking_runs_before_the_general_text_length_limit():
    async def scenario():
        step, ctx = make_context("回答<think>这段隐藏内容远长于配置的长度阈值</think>。")
        step.cfg.text_threshold = 5
        await step.handle(ctx)
        assert ctx.chain[0].text == "回答。"

    asyncio.run(scenario())


def test_strip_thinking_stays_enabled_when_general_cleaning_is_disabled():
    async def scenario():
        step, ctx = make_context("回答<think>隐藏</think>。")
        step.cfg.text_threshold = 0
        await step.handle(ctx)
        assert ctx.chain[0].text == "回答。"

    asyncio.run(scenario())
