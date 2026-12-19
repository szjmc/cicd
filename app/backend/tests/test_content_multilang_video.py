"""
内容创作 v1.1：多语言批量文案 + 短视频生成的测试。

关键约束：
* 多语言按语言码或市场码解析，市场码要映射到正确语言；
* 不支持的语言必须报错，不静默忽略；
* 多语言生成里**单个语言失败不影响其它语言**，且失败项显式标 ``FAILED``；
* 视频生成在**没有启用 VIDEO 工作流**时必须明确失败，且**不产出任何素材**；
* 未登录不得调用多语言生成。
"""
import pytest

from app.agents.content_generation import multilang as ML
from app.agents.content_generation import service as content_service


class _FakeLLM:
    """替换真实 LLM 适配器，避免测试依赖外部模型。"""
    model = "fake-llm"

    def __init__(self, fn):
        self._fn = fn

    def chat(self, messages, temperature=0.2, max_tokens=1024, **kwargs):
        return self._fn(self, messages, task=kwargs.get("task"))
from app.infrastructure.database.session import SessionLocal
from app.models.commerce import Product
from app.models.content import ContentAsset, ContentWorkflow


@pytest.fixture()
def db_session():
    with SessionLocal() as db:
        yield db


@pytest.fixture()
def product(db_session):
    row = (db_session.query(Product)
           .filter(Product.org_id == 1).first())
    assert row is not None, "种子数据应包含商品"
    return row


# ---------------------------------------------------------------- 语言解析
def test_normalize_languages_from_codes():
    """语言码直接可用。"""
    assert ML.normalize_languages({"languages": ["en", "de"]}) == ["en", "de"]


def test_normalize_languages_from_markets():
    """市场码映射到对应语言（海报里的美/英/德/法/西）。"""
    assert ML.normalize_languages({"markets": ["US", "UK", "DE", "FR", "ES"]}) == \
        ["en", "de", "fr", "es"]
    assert ML.normalize_languages({"markets": ["US", "DE"]}) == ["en", "de"]


def test_normalize_languages_accepts_comma_string():
    """也接受逗号分隔字符串。"""
    assert ML.normalize_languages({"languages": "en,ja"}) == ["en", "ja"]


def test_normalize_languages_dedupes():
    """重复语言只保留一次。"""
    assert ML.normalize_languages({"languages": ["en", "en", "US"]}) == ["en"]


def test_normalize_languages_rejects_unknown():
    """不支持的语言必须报错，不静默忽略。"""
    with pytest.raises(ML.MultiLanguageError):
        ML.normalize_languages({"languages": ["klingon"]})


def test_normalize_languages_defaults_to_single():
    """没给语言时回落到 language 字段。"""
    assert ML.normalize_languages({"language": "ja"}) == ["ja"]


def test_supported_languages_cover_poster_markets():
    """支持的语言覆盖海报里的中/英等多语言要求。"""
    for code in ("zh", "en", "de", "fr", "es"):
        assert code in ML.SUPPORTED_LANGUAGES


# ---------------------------------------------------------------- 多语言生成
def test_multi_language_generates_each_language(db_session, product, monkeypatch):
    """一次请求产出多语言，每种语言独立留痕。"""
    from app.agents.content_generation.service import ContentGenerationService

    calls: list[str] = []

    def fake_chat(self, messages, task=None):
        lang = next((m["content"] for m in messages if "输出语言" in m["content"]), "")
        calls.append(lang)
        return {"content": "Title: Test Product\n- bullet one\n", "model": "test",
                "provider": "test", "mock": False, "usage": {}}

    monkeypatch.setattr(content_service, "get_llm", lambda: _FakeLLM(fake_chat))
    out = ML.generate_multi_language_listing(
        db_session, 1, None, {"product_id": product.id, "languages": ["en", "de"]})
    assert out["succeeded"] == 2
    assert out["failed"] == 0
    assert [r["language"] for r in out["results"]] == ["en", "de"]
    assert all(r["task_id"] for r in out["results"])


def test_multi_language_isolation_on_failure(db_session, product, monkeypatch):
    """单个语言失败不影响其它语言，且失败项显式标记。"""
    from app.agents.content_generation.service import ContentGenerationService

    def fake_chat(self, messages, task=None):
        system = next((m["content"] for m in messages if "输出语言" in m["content"]), "")
        if "输出语言 de" in system:
            raise RuntimeError("模拟翻译失败")
        return {"content": "Title: Test Product\n", "model": "test", "provider": "test",
                "mock": False, "usage": {}}

    monkeypatch.setattr(content_service, "get_llm", lambda: _FakeLLM(fake_chat))
    out = ML.generate_multi_language_listing(
        db_session, 1, None, {"product_id": product.id, "languages": ["en", "de"]})
    assert out["succeeded"] == 1
    assert out["failed"] == 1
    failed = [r for r in out["results"] if r["status"] == "FAILED"][0]
    assert failed["language"] == "de"
    assert "模拟翻译失败" in failed["error"]


def test_translate_requires_text(db_session):
    """没有原文不能翻译。"""
    with pytest.raises(ML.MultiLanguageError):
        ML.translate_content(db_session, 1, None, {"text": "  ", "languages": ["en"]})


def test_translate_keeps_source(db_session, monkeypatch):
    """译文要保留原文用于追溯。"""
    from app.agents.content_generation.service import ContentGenerationService

    def fake_chat(self, messages, task=None):
        return {"content": "Hallo Welt", "model": "test", "provider": "test",
                "mock": False, "usage": {}}

    monkeypatch.setattr(content_service, "get_llm", lambda: _FakeLLM(fake_chat))
    out = ML.translate_content(db_session, 1, None,
                                {"text": "你好世界", "languages": ["de"]})
    assert out["results"][0]["content"] == "Hallo Welt"
    assert out["results"][0]["task_id"] is not None


# ---------------------------------------------------------------- 视频生成
def test_video_fails_without_workflow(db_session, product):
    """没有启用的 VIDEO 工作流 → 明确失败，不产出任何素材。"""
    from app.agents.content_generation.service import ContentGenerationService
    svc = ContentGenerationService(db_session, 1, None)
    out = svc.generate_video({"product_id": product.id})
    assert out["status"] == "FAILED"
    assert out["error"] == "VIDEO_PROVIDER_NOT_CONFIGURED"
    assert "未生成任何伪造视频文件" in out["notice"]


def test_video_without_workflow_creates_no_asset(db_session, product):
    """失败路径不得留下任何素材记录。"""
    from app.agents.content_generation.service import ContentGenerationService
    svc = ContentGenerationService(db_session, 1, None)
    before = db_session.query(ContentAsset).filter(
        ContentAsset.org_id == 1, ContentAsset.asset_type == "VIDEO").count()
    svc.generate_video({"product_id": product.id})
    after = db_session.query(ContentAsset).filter(
        ContentAsset.org_id == 1, ContentAsset.asset_type == "VIDEO").count()
    assert before == after


def test_video_uses_configured_workflow(db_session, product, monkeypatch):
    """配置了 VIDEO 工作流时走 ComfyUI 真实路径（此例模拟 ComfyUI 失败）。"""
    from app.agents.content_generation.service import ContentGenerationService
    wf = (db_session.query(ContentWorkflow)
          .filter(ContentWorkflow.org_id == 1,
                  ContentWorkflow.workflow_type == "VIDEO").first())
    if wf is None:
        wf = ContentWorkflow(org_id=1, name="测试视频工作流", workflow_type="VIDEO",
                             comfyui_workflow_id="test-video", is_active=True,
                             config={"nodes": {}})
        db_session.add(wf)
        db_session.commit()
        db_session.refresh(wf)
    else:
        wf.is_active = True
        db_session.commit()

    def fake_video(self, prompt, workflow=None, **kwargs):
        return {"success": False, "mode": "COMFYUI", "error": "COMFYUI_NOT_CONFIGURED",
                "notice": "ComfyUI 未配置/不可达。"}

    from app.infrastructure.external.comfyui import ComfyUIClient
    monkeypatch.setattr(ComfyUIClient, "generate_video", fake_video, raising=False)
    svc = ContentGenerationService(db_session, 1, None)
    out = svc.generate_video({"product_id": product.id})
    assert out["status"] == "FAILED"
    assert out["error"] == "COMFYUI_NOT_CONFIGURED"


def test_comfy_video_has_no_placeholder_fallback():
    """ComfyUI 视频接口没有占位降级：未配置即失败，不返回任何字节。"""
    from app.infrastructure.external.comfyui import ComfyUIClient
    client = ComfyUIClient()
    client.is_configured = False
    out = client.generate_video("prompt", {"a": 1})
    assert out["success"] is False
    assert "video_bytes" not in out
    assert out["error"] == "COMFYUI_NOT_CONFIGURED"


# ---------------------------------------------------------------- API
def test_multi_language_api_requires_login(client):
    """未登录不得生成多语言文案。"""
    r = client.post("/api/v1/content-generation/listing/multi-language",
                    json={"product_id": 1, "languages": ["en"]})
    assert r.status_code in (401, 403)


def test_languages_api_requires_login(client):
    """未登录不得读取语言列表。"""
    r = client.get("/api/v1/content-generation/languages")
    assert r.status_code in (401, 403)


def test_multi_language_api_rejects_bad_language(client, admin_headers):
    """不支持的语言 → 400。"""
    r = client.post("/api/v1/content-generation/listing/multi-language",
                    json={"product_id": 1, "languages": ["klingon"]},
                    headers=admin_headers)
    assert r.status_code == 400
