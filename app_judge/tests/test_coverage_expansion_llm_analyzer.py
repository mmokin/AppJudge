import json
import sys
import types
from types import SimpleNamespace

from PIL import Image

from app_judge.utils import llm_analyzer
from app_judge.utils.llm_analyzer import LLMAnalyzer


def _response(text):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason="stop")]
    )


def test_llm_analyzer_openai_call_paths_without_api(monkeypatch, tmp_path):
    image_path = tmp_path / "screen.png"
    Image.new("RGB", (10, 10), "white").save(image_path)
    xml_path = tmp_path / "screen.xml"
    xml_path.write_text(
        """<hierarchy>
  <node class="android.widget.Button" text="Submit" content-desc="Submit" resource-id="com.demo:id/submit" />
</hierarchy>""",
        encoding="utf-8",
    )

    analyzer = LLMAnalyzer()
    analyzer.gpt_available = True
    calls = []

    class FakeCompletions:
        def create(self, **kwargs):
            calls.append(kwargs)
            return _response('{"score": 8, "observations": ["Submit button is clear", "3 buttons"], "issues": []}')

    analyzer.openai_client = SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions())
    )

    vision = analyzer._call_gpt_vision("judge", ["abc"], temperature=0.15)
    assert vision["score"] == 8
    assert calls[-1]["seed"] == 42
    assert calls[-1]["response_format"] == {"type": "json_object"}

    text = analyzer._call_gpt_text("prompt", system_prompt="system", json_mode=False)
    assert '"score": 8' in text
    assert calls[-1]["messages"][0]["role"] == "system"
    assert "response_format" not in calls[-1]

    result = analyzer.analyze_dimension(
        "accessibility_observation",
        "prompt",
        [str(image_path)],
        xml_paths=[str(xml_path)],
        model="gpt",
        extracted_evidence="evidence",
    )
    assert result["model_used"] == "gpt"
    assert result["verification"]["verified_count"] >= 1
    assert analyzer.classify_screen(str(image_path), str(xml_path), model="gpt")["score"] == 8

    analyzer.gpt_available = False
    assert analyzer._call_gpt_vision("p", [])["error"] == "GPT not available"
    assert analyzer._call_gpt_text("p") == ""


def test_llm_analyzer_gemini_paths_retry_and_batch_analysis(monkeypatch, tmp_path):
    image_path = tmp_path / "screen.png"
    Image.new("RGB", (10, 10), "black").save(image_path)
    analyzer = LLMAnalyzer()
    analyzer.gemini_available = True

    class FakeGenerationConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeGeminiModel:
        calls = 0

        def __init__(self, model_name):
            self.model_name = model_name

        def generate_content(self, parts, generation_config=None):
            FakeGeminiModel.calls += 1
            if isinstance(parts, list) and FakeGeminiModel.calls == 1:
                return SimpleNamespace(text="not json")
            return SimpleNamespace(text='{"score": 7, "observations": ["42% contrast failures"], "issues": []}')

    fake_genai = SimpleNamespace(
        types=SimpleNamespace(GenerationConfig=FakeGenerationConfig),
        GenerativeModel=FakeGeminiModel,
        configure=lambda api_key=None: None,
    )
    monkeypatch.setattr(llm_analyzer, "genai", fake_genai, raising=False)

    gemini = analyzer._call_gemini_vision("prompt", [b"bytes"])
    assert gemini["score"] == 7
    assert FakeGeminiModel.calls == 2
    assert analyzer._call_gemini_text("prompt").startswith('{"score"')

    dimension = analyzer.analyze_dimension("visual_design", "prompt", [str(image_path)], model="gemini")
    assert dimension["model_used"] == "gemini"
    assert analyzer.classify_screen(str(image_path), model="gemini")["score"] == 7

    monkeypatch.setattr(analyzer, "analyze_dimension", lambda dimension, prompt, screenshot_paths, xml_paths=None, model="gpt": {
        "score": {"visual_design": 8, "accessibility": 6}.get(dimension),
        "dimension": dimension,
    })
    all_dims = analyzer.analyze_all_dimensions(
        [str(image_path)],
        prompts={"visual_design": "p", "accessibility": "p"},
        model="gpt",
    )
    assert all_dims["dimensions_scored"] == 2
    assert all_dims["overall_score"] is not None

    analyzer.gemini_available = False
    assert analyzer._call_gemini_vision("p", [])["error"] == "Gemini not available"
    assert analyzer._call_gemini_text("p") == ""


def test_llm_analyzer_gemini_json_failure_enrichment_and_text_dispatch(monkeypatch, tmp_path):
    image_path = tmp_path / "screen.png"
    Image.new("RGB", (10, 10), "white").save(image_path)
    xml_path = tmp_path / "screen.xml"
    xml_path.write_text(
        "<hierarchy><node class='android.widget.TextView' text='Settings' resource-id='com.demo:id/settings' /></hierarchy>",
        encoding="utf-8",
    )

    analyzer = LLMAnalyzer()
    analyzer.gemini_available = True
    analyzer.gpt_available = True

    class GoodGenerationConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class BadJsonGeminiModel:
        def __init__(self, model_name):
            self.model_name = model_name

        def generate_content(self, parts, generation_config=None):
            return SimpleNamespace(text="prefix {bad json} suffix")

    monkeypatch.setattr(
        llm_analyzer,
        "genai",
        SimpleNamespace(
            types=SimpleNamespace(GenerationConfig=GoodGenerationConfig),
            GenerativeModel=BadJsonGeminiModel,
        ),
        raising=False,
    )
    assert analyzer._call_gemini_vision("prompt", [b"x"])["error"] == "JSON parsing failed"

    prompts = []

    def fake_gemini_vision(prompt, images):
        prompts.append(prompt)
        return {"score": 7, "observations": ["Settings is visible"], "issues": []}

    monkeypatch.setattr(analyzer, "_call_gemini_vision", fake_gemini_vision)
    enriched = analyzer._analyze_with_gemini(
        "accessibility",
        "base prompt",
        [str(image_path)],
        xml_paths=[str(xml_path)],
        extracted_evidence="XML-only evidence",
    )
    assert "Extracted Evidence" in prompts[-1]
    assert "verification" in enriched

    classified = analyzer.classify_screen(str(image_path), str(xml_path), model="gemini")
    assert classified["score"] == 7
    assert "UI Text" in prompts[-1]

    monkeypatch.setattr(analyzer, "_call_gpt_text", lambda prompt, system_prompt=None: "gpt text")
    monkeypatch.setattr(analyzer, "_call_gemini_text", lambda prompt: "gemini text")
    assert analyzer.generate_text("p", model="gpt") == "gpt text"
    assert analyzer.generate_text("p", model="gemini") == "gemini text"


def test_llm_analyzer_parsing_and_observation_verification_edge_cases(tmp_path):
    analyzer = LLMAnalyzer()
    xml_path = tmp_path / "screen.xml"
    xml_path.write_text(
        """<hierarchy>
  <node class="android.widget.TextView" text="Settings" content-desc="Settings" resource-id="com.demo:id/settings_link" />
</hierarchy>""",
        encoding="utf-8",
    )

    parsed = analyzer._parse_json_response("```json\n{\"ok\": true}\n```")
    assert parsed == {"ok": True}
    assert analyzer._parse_json_response("not json")["error"] == "JSON parsing failed"
    assert "Settings" in analyzer._extract_text_from_xml(str(xml_path))
    assert analyzer._extract_text_from_xml(str(tmp_path / "missing.xml")) == ""
    verification = analyzer.verify_observations(
        [
            "The Settings link is visible.",
            "A Mystery button appears.",
            "There are 24 screens.",
            "The app feels polished.",
            "Buttons are consistent.",
        ],
        [str(xml_path)],
    )
    reasons = {item["reason"] for item in verification["observations"] if "reason" in item}
    assert "numeric_fact" in reasons
    assert verification["verifiable_count"] >= 2
    assert analyzer.generate_text("p", model="unknown") == ""
    assert analyzer.available_models == []


def test_llm_analyzer_provider_initialization_retry_and_error_paths(monkeypatch, tmp_path):
    fake_openai_mod = types.SimpleNamespace(
        APIConnectionError=ConnectionError,
        APITimeoutError=TimeoutError,
        RateLimitError=RuntimeError,
        InternalServerError=OSError,
    )
    monkeypatch.setitem(sys.modules, "openai", fake_openai_mod)
    monkeypatch.setattr(llm_analyzer, "OPENAI_AVAILABLE", True)
    monkeypatch.setattr(llm_analyzer, "GEMINI_AVAILABLE", True)
    monkeypatch.setattr(llm_analyzer, "OpenAI", lambda api_key=None: SimpleNamespace(api_key=api_key))

    class BrokenGenAI:
        @staticmethod
        def configure(api_key=None):
            raise RuntimeError("bad gemini key")

    monkeypatch.setattr(llm_analyzer, "genai", BrokenGenAI, raising=False)
    analyzer = LLMAnalyzer(openai_api_key="sk-test", gemini_api_key="gemini-test")
    assert analyzer.gpt_available is True
    assert analyzer.gemini_available is False

    tracker_calls = []

    class Tracker:
        def record_openai(self, **kwargs):
            tracker_calls.append(("openai", kwargs))

        def record_gemini(self, **kwargs):
            tracker_calls.append(("gemini", kwargs))

    analyzer.usage_tracker = Tracker()
    analyzer.gpt_available = True

    class RetryCompletions:
        def __init__(self):
            self.calls = 0

        def create(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise ConnectionError("temporary")
            return _response('{"ok": true}')

    completions = RetryCompletions()
    analyzer.openai_client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    monkeypatch.setattr(llm_analyzer.time, "sleep", lambda seconds: None)
    assert analyzer._call_gpt_vision("prompt", ["abc"])["ok"] is True
    assert completions.calls == 2
    assert tracker_calls[-1][0] == "openai"

    class EmptyCompletions:
        def create(self, **kwargs):
            return _response("")

    analyzer.openai_client = SimpleNamespace(chat=SimpleNamespace(completions=EmptyCompletions()))
    assert analyzer._call_gpt_vision("prompt", ["abc"])["error"] == "GPT returned empty response"
    assert analyzer._call_gpt_text("prompt") == ""

    class RaisingCompletions:
        def create(self, **kwargs):
            raise ValueError("fatal")

    analyzer.openai_client = SimpleNamespace(chat=SimpleNamespace(completions=RaisingCompletions()))
    assert "GPT API call failed" in analyzer._call_gpt_vision("prompt", ["abc"])["error"]
    assert analyzer._call_gpt_text("prompt") == ""
    assert any(call[1].get("error") for call in tracker_calls if call[0] == "openai")

    class AlwaysTransientCompletions:
        def __init__(self):
            self.calls = 0

        def create(self, **kwargs):
            self.calls += 1
            raise ConnectionError("still transient")

    transient = AlwaysTransientCompletions()
    analyzer.openai_client = SimpleNamespace(chat=SimpleNamespace(completions=transient))
    try:
        analyzer._gpt_create("model", [{"role": "user", "content": "p"}], max_attempts=2, base_delay_sec=0)
    except ConnectionError as exc:
        assert "still transient" in str(exc)
    else:
        raise AssertionError("transient retry exhaustion should re-raise the last error")
    assert transient.calls == 2

    # Gemini setup failure during the call path records usage and returns an error.
    analyzer.gemini_available = True

    class BadGenerationConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    monkeypatch.setattr(
        llm_analyzer,
        "genai",
        SimpleNamespace(
            types=SimpleNamespace(GenerationConfig=BadGenerationConfig),
                GenerativeModel=lambda model_name: (_ for _ in ()).throw(RuntimeError("model setup failed")),
        ),
        raising=False,
    )
    assert "Gemini API call failed" in analyzer._call_gemini_vision("prompt", [b"x"])["error"]

    # Gemini runtime failure retries once before succeeding.
    class GoodGenerationConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class RetryGeminiModel:
        calls = 0

        def __init__(self, model_name):
            self.model_name = model_name

        def generate_content(self, parts, generation_config=None):
            RetryGeminiModel.calls += 1
            if RetryGeminiModel.calls == 1:
                raise RuntimeError("transient gemini")
            return SimpleNamespace(text='{"ok": true}')

    monkeypatch.setattr(
        llm_analyzer,
        "genai",
        SimpleNamespace(
            types=SimpleNamespace(GenerationConfig=GoodGenerationConfig),
            GenerativeModel=RetryGeminiModel,
        ),
        raising=False,
    )
    assert analyzer._call_gemini_vision("prompt", [b"x"])["ok"] is True
    assert RetryGeminiModel.calls == 2

    class SuccessGeminiModel:
        def __init__(self, model_name):
            self.model_name = model_name

        def generate_content(self, parts, generation_config=None):
            return SimpleNamespace(text="plain text")

    monkeypatch.setattr(
        llm_analyzer,
        "genai",
        SimpleNamespace(
            types=SimpleNamespace(GenerationConfig=GoodGenerationConfig),
            GenerativeModel=SuccessGeminiModel,
        ),
        raising=False,
    )
    assert analyzer._call_gemini_text("prompt") == "plain text"
    assert any(call[0] == "gemini" and call[1]["call_site"] == "gemini_text" and not call[1].get("error") for call in tracker_calls)

    class AlwaysFailingGeminiModel:
        def __init__(self, model_name):
            self.model_name = model_name

        def generate_content(self, parts, generation_config=None):
            raise RuntimeError("fatal vision")

    monkeypatch.setattr(
        llm_analyzer,
        "genai",
        SimpleNamespace(
            types=SimpleNamespace(GenerationConfig=GoodGenerationConfig),
            GenerativeModel=AlwaysFailingGeminiModel,
        ),
        raising=False,
    )
    assert "fatal vision" in analyzer._call_gemini_vision("prompt", [b"x"])["error"]

    class RaisingGeminiModel:
        def __init__(self, model_name):
            pass

        def generate_content(self, parts, generation_config=None):
            raise RuntimeError("fatal gemini")

    monkeypatch.setattr(
        llm_analyzer,
        "genai",
        SimpleNamespace(
            types=SimpleNamespace(GenerationConfig=GoodGenerationConfig),
            GenerativeModel=RaisingGeminiModel,
        ),
        raising=False,
    )
    assert analyzer._call_gemini_text("prompt") == ""

    image_path = tmp_path / "screen.png"
    image_path.write_bytes(b"bad-image")
    assert analyzer._encode_image(str(tmp_path / "missing.png")) is None
    assert analyzer._load_image_bytes(str(tmp_path / "missing.png")) is None
    assert analyzer._analyze_with_gpt("visual_design", "prompt", [str(tmp_path / "missing.png")])["error"] == "No images could be encoded"
    assert analyzer._analyze_with_gemini("visual_design", "prompt", [str(tmp_path / "missing.png")])["error"] == "No images could be loaded"
    analyzer.gpt_available = False
    analyzer.gemini_available = False
    assert analyzer._analyze_with_gpt("visual_design", "prompt", [str(image_path)])["error"] == "GPT not available"
    assert analyzer._analyze_with_gemini("visual_design", "prompt", [str(image_path)])["error"] == "Gemini not available"
    assert analyzer.analyze_dimension("visual_design", "prompt", [str(image_path)], model="unknown")["error"] == "Unknown model: unknown"

    fallback = analyzer.classify_screen(str(tmp_path / "missing.png"), model="unknown")
    assert fallback["screen_type"] == "unknown"

    xml_path = tmp_path / "screen.xml"
    xml_path.write_text(
        """<hierarchy>
  <node class="android.widget.Button" text="Submit" content-desc="Primary Submit" resource-id="com.demo:id/btn_submit" />
</hierarchy>""",
        encoding="utf-8",
    )
    verification = analyzer.verify_observations(
        [
            "The Submit button is prominent.",
            "The 'Ghost' button is visible.",
            "Buttons look consistent.",
            "The brand feels friendly.",
        ],
        [str(xml_path), str(tmp_path / "malformed.xml")],
    )
    reasons = {row.get("reason") for row in verification["observations"]}
    assert "generic_ui_reference" in reasons
    assert "non_ui_observation" in reasons
    assert any(row.get("unmatched_refs") for row in verification["observations"])

    analyzer.gpt_available = True
    analyzer.gemini_available = True
    assert analyzer.available_models == ["gpt", "gemini"]
    assert analyzer.is_available is True


def test_llm_analyzer_provider_init_and_batch_edge_branches(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    monkeypatch.setattr(llm_analyzer, "OPENAI_AVAILABLE", False)
    monkeypatch.setattr(llm_analyzer, "GEMINI_AVAILABLE", False)
    unavailable = LLMAnalyzer()
    assert unavailable.available_models == []

    monkeypatch.setattr(llm_analyzer, "OPENAI_AVAILABLE", True)
    monkeypatch.setattr(llm_analyzer, "GEMINI_AVAILABLE", True)

    class ExplodingOpenAI:
        def __init__(self, api_key=None):
            raise RuntimeError("openai init failed")

    class GoodGenAI:
        @staticmethod
        def configure(api_key=None):
            GoodGenAI.api_key = api_key

    monkeypatch.setattr(llm_analyzer, "OpenAI", ExplodingOpenAI)
    monkeypatch.setattr(llm_analyzer, "genai", GoodGenAI, raising=False)
    analyzer = LLMAnalyzer(openai_api_key="sk-test", gemini_api_key="gemini-test")
    assert analyzer.gpt_available is False
    assert analyzer.gemini_available is True
    assert GoodGenAI.api_key == "gemini-test"

    analyzer = LLMAnalyzer()
    assert analyzer.gpt_available is False
    assert analyzer.gemini_available is False

    image_path = tmp_path / "screen.png"
    Image.new("RGB", (4, 4), "white").save(image_path)
    xml_path = tmp_path / "screen.xml"
    xml_path.write_text(
        "<hierarchy><node class='android.widget.TextView'>Inline Text</node></hierarchy>",
        encoding="utf-8",
    )
    assert "Inline Text" in analyzer._extract_text_from_xml(str(xml_path))
    assert analyzer.verify_observations([], [str(xml_path)])["verified_count"] == 0

    def fake_analyze_dimension(dimension, prompt, screenshot_paths, xml_paths=None, model="gpt"):
        return {"score": "not-a-number" if dimension == "visual_design" else None}

    monkeypatch.setattr(analyzer, "analyze_dimension", fake_analyze_dimension)
    monkeypatch.setattr("app_judge.utils.prompt_templates.get_all_prompts", lambda app_category="default": {
        "visual_design": "p",
        "navigation_clarity": "p",
    })
    all_dims = analyzer.analyze_all_dimensions(
        [str(image_path)],
        prompts=None,
        model="gpt",
    )
    assert all_dims["dimensions_scored"] == 0
    assert all_dims["overall_score"] is None
