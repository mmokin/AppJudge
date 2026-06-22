#!/usr/bin/env python3
"""Classify explored screens into broad UI types."""

import os
import logging
from typing import Dict, List, Any, Optional

logger = logging.getLogger(__name__)


class ScreenClassifier:
    """Classifies app screens by type and purpose using LLM + heuristics."""

    def __init__(self, llm_analyzer=None):
        """
        Args:
            llm_analyzer: Optional LLMAnalyzer instance for AI-based classification
        """
        self.llm = llm_analyzer
        self.classifications = {}
        self.homepage_id = None
        self._initial_states = []

    def add_initial_state(self, screen_id: str):
        """Mark a screen as one of the first states encountered (homepage candidate)."""
        if len(self._initial_states) < 5:
            self._initial_states.append(screen_id)

    def classify_screen(self, screen_id: str, screenshot_path: str,
                        xml_path: str = None, model: str = "gpt") -> Dict[str, Any]:
        """
        Classify a single screen.

        Returns:
            Dict with screen_type, screen_label, has_navigation, etc.
        """
        if self.llm and self.llm.is_available:
            try:
                result = self.llm.classify_screen(screenshot_path, xml_path, model)
                if "error" not in result and "screen_type" in result:
                    result["screen_id"] = screen_id
                    conf = result.get("confidence", 50)
                    try:
                        conf = int(float(conf))
                    except (ValueError, TypeError):
                        conf = 50
                    result["confidence"] = max(0, min(100, conf))
                    self.classifications[screen_id] = result
                    return result
            except Exception as e:
                logger.warning(f"LLM classification failed for {screen_id}, using heuristic: {e}")

        result = self._heuristic_classify(screen_id, xml_path)
        self.classifications[screen_id] = result
        return result

    def _heuristic_classify(self, screen_id: str, xml_path: str = None) -> Dict[str, Any]:
        """Classify screen using heuristics from UI XML."""
        screen_type = "unknown"
        label = "Unknown Screen"
        has_nav = False
        element_count = 0

        if xml_path and os.path.exists(xml_path):
            try:
                import xml.etree.ElementTree as ET
                tree = ET.parse(xml_path)
                root = tree.getroot()

                texts = []
                clickable_count = 0
                has_edittext = False
                has_list = False
                has_tabs = False

                def walk(elem):
                    nonlocal clickable_count, has_edittext, has_list, has_tabs
                    cls = elem.attrib.get("class", "")
                    text = (elem.attrib.get("text", "") or "").lower()
                    clickable = elem.attrib.get("clickable", "false") == "true"

                    if clickable:
                        clickable_count += 1
                    if "EditText" in cls:
                        has_edittext = True
                    if "ListView" in cls or "RecyclerView" in cls:
                        has_list = True
                    if "TabLayout" in cls or "BottomNavigation" in cls:
                        has_tabs = True
                    if text:
                        texts.append(text)
                    for child in elem:
                        walk(child)

                walk(root)
                element_count = clickable_count
                all_text = " ".join(texts)

                login_keywords = ["login", "sign in", "email", "password", "register", "sign up"]
                settings_keywords = ["settings", "preferences", "account", "privacy", "notification"]
                home_keywords = ["home", "dashboard", "welcome", "feed"]

                if has_edittext and any(k in all_text for k in login_keywords):
                    screen_type = "login"
                    label = "Login/Registration Screen"
                elif any(k in all_text for k in settings_keywords):
                    screen_type = "settings"
                    label = "Settings Screen"
                elif has_tabs and clickable_count > 3:
                    screen_type = "home"
                    label = "Home/Dashboard"
                    has_nav = True
                elif has_list:
                    screen_type = "content"
                    label = "Content List"
                elif has_edittext:
                    screen_type = "form"
                    label = "Input Form"
                else:
                    screen_type = "other"
                    label = f"Screen ({clickable_count} actions)"

                has_nav = has_tabs or clickable_count >= 4

            except Exception as e:
                logger.warning(f"Heuristic classification failed for {screen_id}: {e}")

        return {
            "screen_id": screen_id,
            "screen_type": screen_type,
            "screen_label": label,
            "has_navigation": has_nav,
            "interactive_elements_count": element_count,
            "confidence": 0  # Heuristic fallback — no LLM confidence available
        }

    def finalize_homepage(self):
        """Determine the homepage from classified screens."""
        # Prefer early screens explicitly classified as home.
        for sid in self._initial_states:
            if sid in self.classifications:
                if self.classifications[sid].get("screen_type") == "home":
                    self.homepage_id = sid
                    return

        # Otherwise use the first early screen with navigation.
        for sid in self._initial_states:
            if sid in self.classifications:
                if self.classifications[sid].get("has_navigation"):
                    self.homepage_id = sid
                    return

        if self._initial_states:
            self.homepage_id = self._initial_states[0]

    def get_homepage(self) -> Optional[str]:
        """Get the identified homepage screen ID."""
        if self.homepage_id is None:
            self.finalize_homepage()
        return self.homepage_id

    def get_screens_by_type(self, screen_type: str) -> List[str]:
        """Get all screen IDs of a given type."""
        return [sid for sid, data in self.classifications.items()
                if data.get("screen_type") == screen_type]

    def get_all_classifications(self) -> Dict[str, Any]:
        """Get all screen classifications."""
        return self.classifications

    def save_classifications(self, filepath: str):
        """Save classifications to JSON file, annotating the homepage entry.

        Each entry gets an ``is_homepage`` boolean so downstream consumers
        (notably ``QualityMetricsAnalyzer._select_key_screenshots``) can
        identify the homepage without needing the live classifier instance.
        """
        import json
        homepage = self.get_homepage()
        out = {}
        for sid, data in self.classifications.items():
            entry = dict(data)
            entry["is_homepage"] = (sid == homepage)
            out[sid] = entry
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2)
        hp_note = f" (homepage: {homepage[:12]}...)" if homepage else " (no homepage detected)"
        logger.info(f"Saved {len(out)} screen classifications to {filepath}{hp_note}")
