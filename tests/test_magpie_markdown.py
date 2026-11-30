import asyncio
import logging
import os
from types import SimpleNamespace

import pytest
from astrbot.api.message_components import Image, Plain, Reply
from test_official import ModernEvent, OfficialEvent, output_chains, text
from test_output_flow import Event, make_config, make_context, observe

from core.magpie_markdown import (
    PROTOCOL_KEY,
    canonical_path,
    prepare_images,
    registrations,
    requests_markdown,
    safe_reference,
)
from core.official import official_support
from core.pipeline import Pipeline
from core.step.split import SplitStep


def register(event, path, *, url="qqbot-media://image/v1/opaque+token==", **changes):
    entry = {"path": str(path), "url": url, "width": 640, "height": 320}
    entry.update(changes)
    event.set_extra(PROTOCOL_KEY, {"version": 1, "images": [entry]})
    return entry


@pytest.mark.parametrize("platform", ["qq_official", "qq_official_webhook"])
@pytest.mark.parametrize("scene", ["group", "c2c"])
@pytest.mark.parametrize("strategy", ["嵌入", "跟随上段"])
def test_native_meme_stays_below_last_sentence_after_text_splitting(
    tmp_path, platform, scene, strategy,
):
    async def scenario():
        event = OfficialEvent(platform=platform, scene=scene)
        path = tmp_path / "astrbot_plugin_meme_magpie" / "表情 图.png"
        register(event, path)
        config = make_config("split")
        config.split.face_strategy = strategy
        config.qq_official.message_format = "plain"
        config.qq_official.max_text_segments = 0
        event.result.use_t2i_ = True
        ctx = make_context(event, [Plain(text="第一句。第二句。"), Image(file=path.as_uri())])

        await Pipeline(config).run(ctx)

        chains = output_chains(event, ctx)
        assert len(chains) == 2
        assert text(chains[0]) == "第一句。"
        final = text(chains[-1])
        assert final.startswith("第二句。\n\n")
        assert final.endswith("![表情 #320px #160px](qqbot-media://image/v1/opaque+token==)\n")
        assert not any(isinstance(c, Image) for chain in chains for c in chain)
        assert all(call.args[0].use_markdown_ is True for call in event.send.call_args_list)
        assert all(call.args[0].use_t2i_ is False for call in event.send.call_args_list)
        assert event.result.use_markdown_ is True
        assert event.result.use_t2i_ is False
        before = list(ctx.chain)
        await official_support(config).finalize(ctx)
        assert ctx.chain == before
        assert text(ctx.chain).count("![表情") == 1
        assert event.send.call_count == 1

    asyncio.run(scenario())


def test_explicit_standalone_meme_keeps_own_markdown_message(tmp_path):
    async def scenario():
        event = OfficialEvent()
        path = tmp_path / "astrbot_plugin_meme_magpie" / "emoji.png"
        register(event, path)
        config = make_config("split")
        config.split.face_strategy = "单独"
        config.qq_official.max_text_segments = 0
        ctx = make_context(event, [Plain(text="文字。"), Image(file=str(path))])
        await Pipeline(config).run(ctx)
        chains = output_chains(event, ctx)
        assert len(chains) == 2
        assert text(chains[0]) == "文字。"
        assert text(chains[-1]).startswith("\n\n![表情")

    asyncio.run(scenario())


def test_official_direct_markdown_image_logs_component_without_media_url(tmp_path, caplog):
    async def scenario():
        caplog.set_level(logging.INFO, logger="astrbot")
        event = OfficialEvent()
        path = tmp_path / "astrbot_plugin_meme_magpie" / "emoji.png"
        entry = register(event, path)
        config = make_config("split")
        config.split.face_strategy = "单独"
        ctx = make_context(event, [Image(file=str(path)), Plain(text="最后一句。")])

        assert await Pipeline(config).run(ctx)

        chains = output_chains(event, ctx)
        assert len(chains) == 2
        assert entry["url"] in text(chains[0])
        assert text(chains[1]) == "最后一句。"
        records = [r for r in caplog.records if "准备发送第" in r.getMessage()]
        assert [r.getMessage() for r in records] == [
            "[OutputProSplit] 准备发送第1/2段 - Alice Smith/42: [Image]"
        ]
        assert entry["url"] not in caplog.text

    asyncio.run(scenario())


def test_text_soft_limit_does_not_merge_across_standalone_media():
    config = make_config()
    config.qq_official.max_text_segments = 3
    image = Image(file="emoji.png")
    segments = [[Plain(text=str(i))] for i in range(5)] + [[image], [Plain(text="尾文")]]
    limited = official_support(config).limit_segments(segments)
    assert [text(chain) for chain in limited] == ["0", "1", "2\n3\n4", "", "尾文"]
    assert limited[3] == [image]
    assert len(segments[2]) == 1
    assert len(segments[3]) == 1


def test_native_markdown_keeps_at_and_refidx_and_full_text(tmp_path):
    async def scenario():
        event = observe(ModernEvent())
        observe(ModernEvent("interrupt"))
        path = tmp_path / "astrbot_plugin_meme_magpie" / "meme.png"
        register(event, path)
        config = make_config("at", "reply", "split")
        config.reply.include_at = True
        config.split.face_strategy = "跟随上段"
        config.qq_official.max_text_segments = 0
        event.send.side_effect = lambda _message: observe(ModernEvent("another-interrupt"))
        ctx = make_context(event, [Plain(text="第一句。第二句。"), Image(file=str(path))])
        await Pipeline(config).run(ctx)
        assert "第二句。" in text(ctx.chain)
        assert "![表情" in text(ctx.chain)
        assert any(isinstance(c, Reply) and c.id == "REFIDX_anchor" for c in ctx.chain)
        parsed = await type(event)._parse_to_qqofficial(SimpleNamespace(chain=ctx.chain))
        assert '<qqbot-at-user id="42" />' in parsed[0]
        assert not any(isinstance(c, Image) for c in ctx.chain)

    asyncio.run(scenario())


@pytest.mark.parametrize("url", [
    "javascript:alert(1)", "https://example.com/image.png)\nInjected",
    "https://user:password@example.com/image.png", "qqbot-media://other/v1/token",
    "qqbot-media://image/v1/", "qqbot-media://image/v1/token)injection",
    "https://example.com/a%0Ab.png", "https://example.com:invalid/a.png",
    "https://example.com:70000/a.png", "qqbot-media://image/v1/a/b",
    "qqbot-media://image/v1/token?query=1", "qqbot-media://image/v1/token#fragment",
    "https://exam\u00a0ple.com/a.png",
])
def test_invalid_or_unknown_references_preserve_original_image(tmp_path, url):
    event = OfficialEvent()
    path = tmp_path / "meme.png"
    register(event, path, url=url)
    image = Image(file=str(path))
    original = [Plain(text="正文"), image]
    assert prepare_images(event, original) == original
    assert requests_markdown(event) is False


@pytest.mark.parametrize("url,expected", [
    ("https://example.com/a'b.png", "https://example.com/a%27b.png"),
    ("https://example.com/a[1].png", "https://example.com/a%5B1%5D.png"),
    (
        "https://[2001:db8::1]:8443/a'b[1] (2).png?tag=[x]&s='word'#frag ment",
        "https://[2001:db8::1]:8443/a%27b%5B1%5D%20%282%29.png?tag=%5Bx%5D&s=%27word%27#frag%20ment",
    ),
    ("https://example.com/a%.png?x=%broken", "https://example.com/a%25.png?x=%25broken"),
    (
        "https://example.com/a b.png?tag=a b#frag ment",
        "https://example.com/a%20b.png?tag=a%20b#frag%20ment",
    ),
    ("qqbot-media://image/v1/opaque+token==", "qqbot-media://image/v1/opaque+token=="),
])
def test_references_escape_url_data_without_changing_ipv6_authority(tmp_path, url, expected):
    assert safe_reference(url) == expected
    assert safe_reference(expected) == expected
    event = OfficialEvent()
    path = tmp_path / "meme.png"
    register(event, path, url=url)
    image = Image(file=str(path))
    prepared = prepare_images(event, [Plain(text="正文"), image])
    assert len(prepared) == 2
    assert prepared[0].text == "正文"
    assert prepared[1].text.endswith(f"({expected})\n")
    assert not any(isinstance(c, Image) for c in prepared)


def test_undocumented_registration_and_unregistered_images_keep_old_behavior(tmp_path):
    event = OfficialEvent()
    path = tmp_path / "registered.png"
    register(event, path, url="https://example.com/image.png?x=1&y=2")
    unmatched = Image(file=str(tmp_path / "unregistered.png"))
    assert prepare_images(event, [unmatched]) == [unmatched]
    event.extras[PROTOCOL_KEY]["version"] = 2
    assert registrations(event) == {}
    assert requests_markdown(event) is False


def test_onebot_and_ordinary_images_do_not_activate_native_markdown(tmp_path):
    event = Event("onebot")
    path = tmp_path / "meme.png"
    register(event, path)
    image = Image(file=str(path))
    assert requests_markdown(event) is False
    assert prepare_images(event, [image]) == [image]
    step = SplitStep(make_config())
    assert step._is_stealer_emoji_image(Image(file=str(
        tmp_path / "astrbot_plugin_meme_magpie" / "meme.png"
    )))


def test_file_uri_and_platform_path_are_canonicalized_once(tmp_path):
    path = tmp_path / "带 空格%20.png"
    assert canonical_path(path.as_uri()) == canonical_path(str(path))
    if os.name == "nt":
        assert canonical_path(str(path).upper()) == canonical_path(str(path))
