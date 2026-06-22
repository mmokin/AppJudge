#!/usr/bin/env python3
"""LLM provider wrapper for App Judge analysis calls."""

import os
import json
import re
import base64
import logging
import time
from typing import Dict, List, Any, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from app_judge.utils.usage_tracker import UsageAccumulator

try:
    from openai import OpenAI
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False

try:
    import google.generativeai as genai
    GEMINI_AVAILABLE = True
except ImportError:
    GEMINI_AVAILABLE = False

logger = logging.getLogger(__name__)

# Defaults are module-level so data-bank records can cite them without an API key.
DEFAULT_GPT_VISION_MODEL = "gpt-5.4-nano"
DEFAULT_GPT_TEXT_MODEL = "gpt-5.4-nano"
DEFAULT_GEMINI_VISION_MODEL = "gemini-2.5-flash-lite"

# Observation verification patterns.
_QUOTED_ELEMENT_RE = re.compile(
    r"""['"\u2018\u2019\u201c\u201d]([^'"\u2018\u2019\u201c\u201d]{2,40})['"\u2018\u2019\u201c\u201d]""",
    re.IGNORECASE
)
# Captures named UI references such as "Submit button" but avoids generic phrases.
_NAMED_ELEMENT_RE = re.compile(
    r'(?<!\w)(?!The\s|A\s|An\s|This\s|That\s|Each\s|Every\s|Some\s|No\s)'
    r'([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\s+'
    r'(?:button|icon|menu|tab|field|bar|link|label|input|form|dialog|switch|'
    r'checkbox|slider|toggle|card|section|header|footer|toolbar|drawer|screen)\b'
)
_UI_TYPE_WORDS = frozenset({
    'button', 'icon', 'menu', 'tab', 'field', 'bar', 'link', 'label',
    'input', 'form', 'dialog', 'switch', 'checkbox', 'slider', 'toggle',
    'card', 'section', 'header', 'footer', 'toolbar', 'drawer', 'screen',
    'image', 'text', 'list', 'grid', 'spinner', 'progress', 'popup',
    'toast', 'snackbar', 'navigation',
})


class LLMAnalyzer:
    """Unified LLM interface supporting GPT and Gemini for app quality assessment."""

    def __init__(self, openai_api_key: Optional[str] = None,
                 gemini_api_key: Optional[str] = None,
                 usage_tracker: Optional["UsageAccumulator"] = None,
                 gemini_model: Optional[str] = None):
        """Initialize provider clients and optional usage tracking."""
        self.openai_api_key = openai_api_key or os.environ.get("OPENAI_API_KEY")
        self.gemini_api_key = gemini_api_key or os.environ.get("GEMINI_API_KEY")
        self.usage_tracker = usage_tracker

        self.gpt_vision_model = DEFAULT_GPT_VISION_MODEL
        self.gpt_text_model = DEFAULT_GPT_TEXT_MODEL

        self.gemini_vision_model = gemini_model or DEFAULT_GEMINI_VISION_MODEL

        self.openai_client = None
        self.gpt_available = False
        self.gemini_available = False

        self._init_openai()
        self._init_gemini()

        if not self.gpt_available and not self.gemini_available:
            logger.warning("No LLM providers available - analysis will use heuristic fallbacks only")

    def _init_openai(self):
        """Initialize OpenAI client."""
        if not OPENAI_AVAILABLE:
            logger.info("OpenAI package not installed - GPT analysis disabled")
            return
        if not self.openai_api_key:
            logger.info("No OpenAI API key - GPT analysis disabled")
            return
        try:
            self.openai_client = OpenAI(api_key=self.openai_api_key)
            self.gpt_available = True
            logger.info(f"OpenAI initialized: vision={self.gpt_vision_model}, text={self.gpt_text_model}")
        except Exception as e:
            logger.error(f"Failed to initialize OpenAI: {e}")

    def _init_gemini(self):
        """Initialize Google Gemini client."""
        if not GEMINI_AVAILABLE:
            logger.info("google-generativeai package not installed - Gemini analysis disabled")
            return
        if not self.gemini_api_key:
            logger.info("No Gemini API key - Gemini analysis disabled")
            return
        try:
            genai.configure(api_key=self.gemini_api_key)
            self.gemini_available = True
            logger.info(f"Gemini initialized: model={self.gemini_vision_model}")
        except Exception as e:
            logger.error(f"Failed to initialize Gemini: {e}")

    def _encode_image(self, image_path: str) -> Optional[str]:
        """Encode an image file to base64."""
        try:
            with open(image_path, "rb") as f:
                return base64.b64encode(f.read()).decode("utf-8")
        except Exception as e:
            logger.error(f"Error encoding image {image_path}: {e}")
            return None

    def _load_image_bytes(self, image_path: str) -> Optional[bytes]:
        """Load raw image bytes for Gemini."""
        try:
            with open(image_path, "rb") as f:
                return f.read()
        except Exception as e:
            logger.error(f"Error loading image {image_path}: {e}")
            return None

    def _extract_text_from_xml(self, xml_path: str) -> str:
        """Extract text content from a UI hierarchy XML file."""
        try:
            import xml.etree.ElementTree as ET
            tree = ET.parse(xml_path)
            root = tree.getroot()
            texts = []

            def walk(element):
                if element.text and element.text.strip():
                    texts.append(element.text.strip())
                desc = element.attrib.get("content-desc", "").strip()
                if desc:
                    texts.append(f"[content-desc: {desc}]")
                for child in element:
                    walk(child)

            walk(root)
            return "\n".join(texts)
        except Exception:
            return ""

    def verify_observations(self, observations: List[str],
                            xml_paths: List[str]) -> Dict[str, Any]:
        """Cross-check LLM observations against XML UI hierarchy evidence."""
        if not observations:
            return {
                "observations": [], "verification_rate": 0.0,
                "verified_count": 0, "verifiable_count": 0,
            }

        xml_texts = set()       # visible text, content-desc values
        xml_res_ids = set()     # resource-id values (often camelCase)
        xml_classes = set()     # short class names (e.g. "button", "edittext")

        import xml.etree.ElementTree as ET

        for xp in xml_paths:
            if not xp or not os.path.exists(xp):
                continue
            try:
                tree = ET.parse(xp)
                for elem in tree.iter():
                    cls = elem.attrib.get("class", "")
                    if cls:
                        short = cls.rsplit(".", 1)[-1].lower()
                        xml_classes.add(short)

                    for attr in ("text", "content-desc"):
                        val = elem.attrib.get(attr, "").strip().lower()
                        if val and len(val) >= 2:
                            xml_texts.add(val)

                    rid = elem.attrib.get("resource-id", "").strip().lower()
                    if rid:
                        short_rid = rid.rsplit("/", 1)[-1] if "/" in rid else rid
                        xml_res_ids.add(short_rid)
                        words = re.split(r'[_\-]', short_rid)
                        for w in words:
                            if len(w) >= 3:
                                xml_res_ids.add(w)

                    if elem.text and elem.text.strip() and len(elem.text.strip()) >= 2:
                        xml_texts.add(elem.text.strip().lower())
            except Exception:
                continue

        all_corpus = xml_texts | xml_res_ids | xml_classes

        verified_observations = []
        verified_count = 0

        # Numeric observations can be verified by shape even without element refs.
        numeric_fact_patterns = [
            r"\d+(?:\.\d+)?\s*%",
            r"\b\d+\s*(?:of|/)\s*\d+\b",
            r"\d+\s*(?:x|×|by)\s*\d+\s*(?:px|dp|pt|pts)\b",
            r"\d+(?:\.\d+)?\s*:\s*\d+",
            r"\b\d+\s+(?:[A-Za-z][\w-]*\s+){0,3}"
            r"(?:elements?|screens?|touch\s+targets?|instances?|"
            r"issues?|calls?|cases?|columns?|rows?|controls?|buttons?|"
            r"labels?|tokens?|taps?|clicks?|overlays?|dialogs?|modals?|"
            r"results?|findings?|errors?|warnings?|infos?|violations?|"
            r"contrast\s+failures?|invisible\s+text|mismatches?)\b",
        ]
        numeric_fact_re = re.compile("|".join(numeric_fact_patterns), re.IGNORECASE)

        for obs in observations:
            obs_lower = obs.lower()

            if numeric_fact_re.search(obs):
                verified_observations.append({
                    "text": obs,
                    "verified": True,
                    "reason": "numeric_fact",
                })
                verified_count += 1
                continue

            has_ui_word = any(w in obs_lower for w in _UI_TYPE_WORDS)

            if not has_ui_word:
                verified_observations.append({
                    "text": obs, "verified": None, "reason": "non_ui_observation",
                })
                continue

            specific_refs = set()

            for match in _QUOTED_ELEMENT_RE.finditer(obs):
                ref = match.group(1).strip().lower()
                if ref and len(ref) >= 2:
                    specific_refs.add(ref)

            for match in _NAMED_ELEMENT_RE.finditer(obs):
                ref = match.group(1).strip().lower()
                if ref and len(ref) >= 2:
                    specific_refs.add(ref)

            if not specific_refs:
                verified_observations.append({
                    "text": obs, "verified": None, "reason": "generic_ui_reference",
                })
                continue

            found_refs = []
            missing_refs = []
            for ref in specific_refs:
                matched = False
                for corpus_item in all_corpus:
                    if ref == corpus_item:
                        matched = True
                        break
                    shorter, longer = (ref, corpus_item) if len(ref) <= len(corpus_item) else (corpus_item, ref)
                    if shorter in longer and len(shorter) / max(len(longer), 1) >= 0.7:
                        matched = True
                        break
                if matched:
                    found_refs.append(ref)
                else:
                    missing_refs.append(ref)

            is_verified = len(found_refs) > 0
            verified_observations.append({
                "text": obs,
                "verified": is_verified,
                "matched_refs": found_refs,
                "unmatched_refs": missing_refs,
            })
            if is_verified:
                verified_count += 1

        verifiable = [o for o in verified_observations if o["verified"] is not None]
        rate = verified_count / len(verifiable) if verifiable else 0.0

        return {
            "observations": verified_observations,
            "verification_rate": round(rate, 4),
            "verified_count": verified_count,
            "verifiable_count": len(verifiable),
            "total_observations": len(observations),
            "xml_corpus_size": len(all_corpus),
        }

    def _gpt_create(self, model, messages, *, temperature: float = 0.4,
                    json_mode: bool = True, max_attempts: int = 3,
                    base_delay_sec: float = 1.0):
        """Call OpenAI chat completions with fixed temperature, JSON mode and retry handling."""
        # Lazy import keeps test and no-API environments importable.
        try:
            import openai as _openai
            transient_errors = (
                _openai.APIConnectionError,
                _openai.APITimeoutError,
                _openai.RateLimitError,
                _openai.InternalServerError,
            )
        except Exception:  # pragma: no cover - test env without openai
            transient_errors = (ConnectionError, TimeoutError)

        kwargs = {
            "model": model,
            "messages": messages,
            "seed": 42,
            "temperature": temperature,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        last_error = None
        for attempt in range(1, max_attempts + 1):
            try:
                return self.openai_client.chat.completions.create(**kwargs)
            except transient_errors as exc:
                last_error = exc
                if attempt >= max_attempts:
                    break
                backoff = base_delay_sec * (2 ** (attempt - 1))
                logger.warning(
                    "OpenAI transient error (attempt %d/%d): %s — retrying in %.1fs",
                    attempt, max_attempts, exc, backoff,
                )
                time.sleep(backoff)
        raise last_error

    def _call_gpt_vision(self, prompt: str, base64_images: List[str],
                         *, temperature: float = 0.4,
                         json_mode: bool = True) -> Dict[str, Any]:
        """Call OpenAI Vision API with one or more images.

        Defaults are tuned for dimension scoring; callers that need stricter
        determinism, such as accessibility verification, pass a lower value.
        """
        if not self.gpt_available:
            return {"error": "GPT not available"}

        content = [{"type": "text", "text": prompt}]
        for img in base64_images:
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{img}", "detail": "high"}
            })

        messages = [{"role": "user", "content": content}]
        model = self.gpt_vision_model
        started_at = time.perf_counter()

        try:
            response = self._gpt_create(
                model, messages,
                temperature=temperature, json_mode=json_mode,
            )
            if self.usage_tracker is not None:
                self.usage_tracker.record_openai(
                    call_site="gpt_vision", model=model,
                    response=response, started_at=started_at,
                )
            text = response.choices[0].message.content or ""
            text = text.strip()

            if not text:
                logger.warning(f"GPT returned empty response (finish_reason={response.choices[0].finish_reason})")
                return {"error": "GPT returned empty response"}

            return self._parse_json_response(text)

        except Exception as e:
            if self.usage_tracker is not None:
                self.usage_tracker.record_openai(
                    call_site="gpt_vision", model=model,
                    response=None, started_at=started_at, error=str(e),
                )
            logger.error(f"GPT vision call failed: {e}")
            return {"error": f"GPT API call failed: {e}"}

    def _call_gpt_text(self, prompt: str, system_prompt: str = None,
                       *, temperature: float = 0.4,
                       json_mode: bool = True) -> str:
        """Call GPT text model.

        Defaults to temperature 0.4 with JSON mode enabled. Callers that need
        free prose can opt out via ``json_mode=False``.
        """
        if not self.gpt_available:
            return ""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        model = self.gpt_text_model
        started_at = time.perf_counter()

        try:
            resp = self._gpt_create(
                model, messages,
                temperature=temperature, json_mode=json_mode,
            )
            if self.usage_tracker is not None:
                self.usage_tracker.record_openai(
                    call_site="gpt_text", model=model,
                    response=resp, started_at=started_at,
                )
            return (resp.choices[0].message.content or "").strip()
        except Exception as e:
            if self.usage_tracker is not None:
                self.usage_tracker.record_openai(
                    call_site="gpt_text", model=model,
                    response=None, started_at=started_at, error=str(e),
                )
            logger.error(f"GPT text call failed: {e}")
            return ""

    def _call_gemini_vision(self, prompt: str, image_bytes_list: List[bytes],
                            mime_type: str = "image/png") -> Dict[str, Any]:
        """Call Gemini Vision API with images."""
        if not self.gemini_available:
            return {"error": "Gemini not available"}

        model_name = self.gemini_vision_model
        gen_config = genai.types.GenerationConfig(
            temperature=0.4,
            max_output_tokens=65536,
            response_mime_type="application/json",
        )

        try:
            parts = [prompt]
            for img_bytes in image_bytes_list:
                parts.append({"mime_type": mime_type, "data": img_bytes})
            model = genai.GenerativeModel(model_name)
        except Exception as e:
            started_at = time.perf_counter()
            if self.usage_tracker is not None:
                self.usage_tracker.record_gemini(
                    call_site="gemini_vision", model=model_name,
                    response=None, started_at=started_at, error=str(e),
                )
            logger.error(f"Gemini vision setup failed: {e}")
            return {"error": f"Gemini API call failed: {e}"}

        last_result = None
        for attempt in range(1, 3):
            started_at = time.perf_counter()
            try:
                response = model.generate_content(parts, generation_config=gen_config)
                if self.usage_tracker is not None:
                    self.usage_tracker.record_gemini(
                        call_site="gemini_vision", model=model_name,
                        response=response, started_at=started_at,
                    )

                text = response.text.strip()
                last_result = self._parse_json_response(text)
                if last_result.get("error") != "JSON parsing failed":
                    return last_result

                if attempt < 2:
                    logger.warning(
                        "Gemini vision returned unparseable JSON from %s; retrying once",
                        model_name,
                    )

            except Exception as e:
                if self.usage_tracker is not None:
                    self.usage_tracker.record_gemini(
                        call_site="gemini_vision", model=model_name,
                        response=None, started_at=started_at, error=str(e),
                    )
                if attempt < 2:
                    logger.warning(
                        "Gemini vision call failed for %s (attempt %d/2): %s; retrying once",
                        model_name, attempt, e,
                    )
                    time.sleep(1.0)
                    continue
                logger.error(f"Gemini vision call failed: {e}")
                return {"error": f"Gemini API call failed: {e}"}

        return last_result or {"error": "JSON parsing failed"}

    def _call_gemini_text(self, prompt: str) -> str:
        """Call Gemini text model."""
        if not self.gemini_available:
            return ""
        model_name = self.gemini_vision_model
        started_at = time.perf_counter()
        try:
            model = genai.GenerativeModel(model_name)
            config = genai.types.GenerationConfig()
            response = model.generate_content(prompt, generation_config=config)
            if self.usage_tracker is not None:
                self.usage_tracker.record_gemini(
                    call_site="gemini_text", model=model_name,
                    response=response, started_at=started_at,
                )
            return response.text.strip()
        except Exception as e:
            if self.usage_tracker is not None:
                self.usage_tracker.record_gemini(
                    call_site="gemini_text", model=model_name,
                    response=None, started_at=started_at, error=str(e),
                )
            logger.error(f"Gemini text call failed: {e}")
            return ""

    def _parse_json_response(self, text: str) -> Dict[str, Any]:
        """Extract JSON from LLM response text."""
        cleaned = text.replace("```json", "").replace("```", "").strip()

        start = cleaned.find("{")
        end = cleaned.rfind("}") + 1
        if start >= 0 and end > start:
            try:
                return json.loads(cleaned[start:end])
            except json.JSONDecodeError:
                pass

        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            logger.warning(f"Could not parse JSON from LLM response (first 200 chars): {text[:200]}")
            return {"error": "JSON parsing failed", "raw_response": text[:500]}

    def analyze_dimension(self, dimension: str, prompt: str,
                          screenshot_paths: List[str],
                          xml_paths: List[str] = None,
                          model: str = "gpt",
                          extracted_evidence: str = "") -> Dict[str, Any]:
        """
        Analyze screenshots for a specific quality dimension.

        Args:
            dimension: One of visual_design, navigation_clarity, accessibility,
                       content_quality, overall_ux
            prompt: The structured prompt for this dimension
            screenshot_paths: List of screenshot file paths
            xml_paths: Optional list of corresponding XML file paths
            model: "gpt" or "gemini"
            extracted_evidence: Pre-processed evidence text to include in prompt.
                               Contains data the LLM cannot see in screenshots
                               (UTG graph, XML bounds, content-desc, etc.)

        Returns:
            Dict with score (1-10), observations, issues, and raw response
        """
        if model == "gpt":
            return self._analyze_with_gpt(dimension, prompt, screenshot_paths, xml_paths,
                                          extracted_evidence=extracted_evidence)
        elif model == "gemini":
            return self._analyze_with_gemini(dimension, prompt, screenshot_paths, xml_paths,
                                             extracted_evidence=extracted_evidence)
        else:
            return {"error": f"Unknown model: {model}"}

    # Verification paths use lower temperatures than general scoring.
    _DIMENSION_TEMPERATURE = {
        "accessibility_verification": 0.15,
        "accessibility_observation":  0.30,
    }

    def _analyze_with_gpt(self, dimension: str, prompt: str,
                          screenshot_paths: List[str],
                          xml_paths: List[str] = None,
                          extracted_evidence: str = "") -> Dict[str, Any]:
        """Run GPT-based analysis."""
        if not self.gpt_available:
            return self._fallback_result(dimension, "GPT not available")

        base64_images = []
        # Caller owns screen selection.
        for path in screenshot_paths:
            encoded = self._encode_image(path)
            if encoded:
                base64_images.append(encoded)

        if not base64_images:
            return self._fallback_result(dimension, "No images could be encoded")

        enriched_prompt = prompt
        if extracted_evidence:
            enriched_prompt += "\n\n--- Extracted Evidence (data not visible in screenshots) ---\n"
            enriched_prompt += extracted_evidence

        temperature = self._DIMENSION_TEMPERATURE.get(dimension, 0.4)
        result = self._call_gpt_vision(
            enriched_prompt, base64_images, temperature=temperature,
        )
        result["model_used"] = "gpt"
        result["dimension"] = dimension

        if xml_paths and result.get("observations"):
            verification = self.verify_observations(result["observations"], xml_paths)
            result["verification"] = verification

        return result

    def _analyze_with_gemini(self, dimension: str, prompt: str,
                             screenshot_paths: List[str],
                             xml_paths: List[str] = None,
                             extracted_evidence: str = "") -> Dict[str, Any]:
        """Run Gemini-based analysis."""
        if not self.gemini_available:
            return self._fallback_result(dimension, "Gemini not available")

        image_bytes_list = []
        # Caller owns screen selection.
        for path in screenshot_paths:
            img_bytes = self._load_image_bytes(path)
            if img_bytes:
                image_bytes_list.append(img_bytes)

        if not image_bytes_list:
            return self._fallback_result(dimension, "No images could be loaded")

        enriched_prompt = prompt
        if extracted_evidence:
            enriched_prompt += "\n\n--- Extracted Evidence (data not visible in screenshots) ---\n"
            enriched_prompt += extracted_evidence

        result = self._call_gemini_vision(enriched_prompt, image_bytes_list)
        result["model_used"] = "gemini"
        result["dimension"] = dimension

        if xml_paths and result.get("observations"):
            verification = self.verify_observations(result["observations"], xml_paths)
            result["verification"] = verification

        return result

    def _fallback_result(self, dimension: str, reason: str) -> Dict[str, Any]:
        """Return a default fallback result when LLM is unavailable."""
        return {
            "dimension": dimension,
            "score": None,
            "observations": [],
            "issues": [],
            "error": reason,
            "model_used": "none"
        }

    def analyze_all_dimensions(self, screenshot_paths: List[str],
                               xml_paths: List[str] = None,
                               prompts: Dict[str, str] = None,
                               model: str = "gpt",
                               app_category: str = "default") -> Dict[str, Any]:
        """
        Analyze all 5 quality dimensions for an app.

        Args:
            screenshot_paths: List of screenshot paths
            xml_paths: Optional XML paths
            prompts: Dict mapping dimension name to prompt string
            model: "gpt" or "gemini"
            app_category: App category for weight selection

        Returns:
            Dict with per-dimension results and aggregate score
        """
        from app_judge.utils.prompt_templates import get_all_prompts
        from app_judge.models.metrics.config import get_category_weights

        if prompts is None:
            prompts = get_all_prompts(app_category=app_category)

        weights = get_category_weights(app_category)
        results = {}
        weighted_sum = 0.0
        dimensions_scored = 0

        for dimension, prompt in prompts.items():
            logger.info(f"Analyzing {dimension} with {model}...")
            result = self.analyze_dimension(
                dimension, prompt, screenshot_paths, xml_paths, model
            )
            results[dimension] = result

            score = result.get("score")
            if score is not None:
                try:
                    score_float = float(score)
                    weight = weights.get(dimension, 0.2)
                    weighted_sum += score_float * weight
                    dimensions_scored += 1
                except (ValueError, TypeError):
                    pass

        # LLM scores are 1-10; reports use 0-100.
        overall_score = (weighted_sum / max(sum(
            weights.get(d, 0.2) for d in results if results[d].get("score") is not None
        ), 0.01)) * 10 if dimensions_scored > 0 else None

        return {
            "dimensions": results,
            "overall_score": overall_score,
            "model": model,
            "app_category": app_category,
            "dimensions_scored": dimensions_scored
        }

    def classify_screen(self, screenshot_path: str, xml_path: str = None,
                        model: str = "gpt") -> Dict[str, Any]:
        """Classify a single screen's type and purpose."""
        prompt = """Analyze this app screenshot and classify it. Respond ONLY in JSON format:
{
    "screen_type": "home|settings|login|content|navigation|form|error|loading|other",
    "screen_label": "brief descriptive label",
    "has_navigation": true/false,
    "interactive_elements_count": number,
    "confidence": number (0-100, how confident you are in your classification as a percentage)
}

For confidence: 90-100 means you are very sure of the classification, 60-80 means reasonably confident, below 50 means uncertain."""

        if model == "gpt" and self.gpt_available:
            encoded = self._encode_image(screenshot_path)
            if encoded:
                enriched = prompt
                if xml_path and os.path.exists(xml_path):
                    enriched += f"\n\nUI Text:\n{self._extract_text_from_xml(xml_path)[:800]}"
                return self._call_gpt_vision(enriched, [encoded])
        elif model == "gemini" and self.gemini_available:
            img_bytes = self._load_image_bytes(screenshot_path)
            if img_bytes:
                enriched = prompt
                if xml_path and os.path.exists(xml_path):
                    enriched += f"\n\nUI Text:\n{self._extract_text_from_xml(xml_path)[:800]}"
                return self._call_gemini_vision(enriched, [img_bytes])

        return {
            "screen_type": "unknown",
            "screen_label": "Unknown Screen",
            "has_navigation": False,
            "interactive_elements_count": 0,
            "confidence": 0,
            "error": "No LLM available"
        }

    def generate_text(self, prompt: str, system_prompt: str = None,
                      model: str = "gpt") -> str:
        """Generate text using specified model."""
        if model == "gpt":
            return self._call_gpt_text(prompt, system_prompt)
        elif model == "gemini":
            return self._call_gemini_text(prompt)
        return ""

    @property
    def is_available(self) -> bool:
        """Check if any LLM provider is available."""
        return self.gpt_available or self.gemini_available

    @property
    def available_models(self) -> List[str]:
        """List available model providers."""
        models = []
        if self.gpt_available:
            models.append("gpt")
        if self.gemini_available:
            models.append("gemini")
        return models
