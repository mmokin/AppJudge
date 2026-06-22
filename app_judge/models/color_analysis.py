#!/usr/bin/env python3
"""Colour extraction and contrast helpers for App Judge."""

import os
from typing import List, Dict, Optional, Tuple, Any, Union
import numpy as np
from PIL import Image
from sklearn.cluster import KMeans
import colorsys

def rgb_to_hex(rgb):
    """Convert RGB color to hex format."""
    return '#{:02x}{:02x}{:02x}'.format(int(rgb[0]), int(rgb[1]), int(rgb[2]))

def rgb_to_hsl(rgb):
    """Convert RGB color to HSL format."""
    r, g, b = [c/255.0 for c in rgb]
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return {
        'h': round(h * 360),
        's': round(s * 100),
        'l': round(l * 100)
    }

def calculate_luminance(rgb):
    """Calculate relative luminance from RGB values as per WCAG 2.0."""
    r, g, b = [c/255.0 for c in rgb]

    r = r / 12.92 if r <= 0.03928 else ((r + 0.055) / 1.055) ** 2.4
    g = g / 12.92 if g <= 0.03928 else ((g + 0.055) / 1.055) ** 2.4
    b = b / 12.92 if b <= 0.03928 else ((b + 0.055) / 1.055) ** 2.4

    return 0.2126 * r + 0.7152 * g + 0.0722 * b

def calculate_contrast_ratio(fg_rgb, bg_rgb):
    """Calculate contrast ratio between foreground and background colors as per WCAG 2.0."""
    l1 = calculate_luminance(fg_rgb)
    l2 = calculate_luminance(bg_rgb)

    if l1 > l2:
        return (l1 + 0.05) / (l2 + 0.05)
    else:
        return (l2 + 0.05) / (l1 + 0.05)

def extract_dominant_colors(image_path, n_colors=5):
    """Extract N dominant colors from an image using K-means clustering."""
    try:
        if not isinstance(image_path, str):
            raise TypeError(f"Expected string path, got {type(image_path)}")

        if not os.path.exists(image_path):
            raise FileNotFoundError(f"Image file not found: {image_path}")

        with Image.open(image_path) as img:
            try:
                img.load()
            except Exception as img_error:
                 raise IOError(f"Failed to load image data from file: {img_error}")

            img_resized = img.resize((150, 150))

            if img_resized.mode != 'RGB':
                img_rgb = img_resized.convert('RGB')
                if img_rgb is not img_resized:
                    img_resized.close()
            else:
                img_rgb = img_resized

            img_array = np.array(img_rgb)
            img_rgb.close()

        if len(img_array.shape) != 3 or img_array.shape[2] != 3:
            raise ValueError(f"Invalid image format: expected RGB image, got shape {img_array.shape}")

        pixels = img_array.reshape(-1, 3)

        kmeans = KMeans(n_clusters=n_colors, random_state=42, n_init=10)
        kmeans.fit(pixels)

        colors = kmeans.cluster_centers_
        labels = kmeans.labels_
        counts = np.bincount(labels)

        color_counts = list(zip(colors, counts))
        color_counts.sort(key=lambda x: x[1], reverse=True)

        total_pixels = len(labels)
        dominant_colors = []
        for color, count in color_counts:
            percentage = (count / total_pixels) * 100
            color_rgb = [int(c) for c in color]
            hex_color = rgb_to_hex(color_rgb)
            hsl_values = rgb_to_hsl(color_rgb)
            
            dominant_colors.append({
                'rgb': color_rgb,
                'hex': hex_color,
                'hsl': hsl_values,
                'percentage': percentage
            })
            
        return dominant_colors
    except Exception as e:
        print(f"Error processing image {image_path}: {e}")
        return None

def analyze_text_contrast(text_rgb, background_rgb):
    """Analyze text contrast against background for WCAG accessibility standards."""
    contrast_ratio = calculate_contrast_ratio(text_rgb, background_rgb)

    result = {
        'ratio': round(contrast_ratio, 2),
        'wcag_aa_normal': contrast_ratio >= 4.5,
        'wcag_aa_large': contrast_ratio >= 3.0,
        'wcag_aaa_normal': contrast_ratio >= 7.0,
        'wcag_aaa_large': contrast_ratio >= 4.5,
    }

    if result['wcag_aaa_normal']:
        result['compliance'] = 'AAA'
        result['description'] = 'Excellent contrast ratio that exceeds all WCAG accessibility standards.'
    elif result['wcag_aa_normal']:
        result['compliance'] = 'AA'
        result['description'] = 'Good contrast ratio that meets WCAG AA accessibility standards for all text.'
    elif result['wcag_aa_large']:
        result['compliance'] = 'AA (Large Text Only)'
        result['description'] = 'Moderate contrast that only meets WCAG standards for large text (18pt+).'
    else:
        result['compliance'] = 'Fails WCAG'
        result['description'] = 'Poor contrast ratio that fails to meet WCAG accessibility standards. Consider adjusting colors.'
    
    return result

def calculate_color_similarity(color1_rgb, color2_rgb):
    """Return cosine similarity between two RGB colours."""
    c1 = np.array([c/255.0 for c in color1_rgb])
    c2 = np.array([c/255.0 for c in color2_rgb])

    dot_product = np.dot(c1, c2)
    norm1 = np.linalg.norm(c1)
    norm2 = np.linalg.norm(c2)
    
    if norm1 == 0 or norm2 == 0:
        return 0.0
    
    similarity = dot_product / (norm1 * norm2)
    return max(0.0, min(1.0, similarity))

def check_wcag_compliance(contrast_ratio, text_size='normal'):
    """Check WCAG contrast compliance for normal or large text."""
    if text_size == 'large':
        aa_threshold = 3.0
        aaa_threshold = 4.5
    else:
        aa_threshold = 4.5
        aaa_threshold = 7.0
    
    return {
        'wcag_aa': contrast_ratio >= aa_threshold,
        'wcag_aaa': contrast_ratio >= aaa_threshold,
        'ratio': round(contrast_ratio, 2),
        'aa_threshold': aa_threshold,
        'aaa_threshold': aaa_threshold
    }

def extract_element_contrast(image_path: str, xml_path: str) -> List[Dict]:
    """
    For each text/image element with bounds, crop the screenshot at that location,
    determine foreground and background colors via K-means(k=2), compute WCAG contrast.

    Returns list of per-element contrast results with bounds for annotated screenshots.
    """
    import xml.etree.ElementTree as ET

    try:
        img = Image.open(image_path).convert("RGB")
    except Exception:
        return []

    img_array = np.array(img)
    img_h, img_w = img_array.shape[:2]

    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
    except Exception:
        return []

    # Purely structural containers - no visual content to contrast-check
    LAYOUT_ONLY_CLASSES = {"FrameLayout", "LinearLayout", "RelativeLayout",
                           "ConstraintLayout", "CoordinatorLayout", "ViewGroup",
                           "ScrollView", "HorizontalScrollView", "NestedScrollView",
                           "RecyclerView", "ListView", "GridView"}

    IMAGE_CLASSES = {"ImageView", "ImageButton", "AppCompatImageView",
                     "AppCompatImageButton", "CircleImageView", "ShapeableImageView",
                     "PhotoView", "GifImageView"}

    results = []
    for elem in root.iter():
        cls = elem.attrib.get("class", "").rsplit(".", 1)[-1] if "." in elem.attrib.get("class", "") else elem.attrib.get("class", "")
        text = elem.attrib.get("text", "").strip()
        content_desc = elem.attrib.get("content-desc", "").strip()
        resource_id = elem.attrib.get("resource-id", "")
        short_id = resource_id.rsplit("/", 1)[-1] if "/" in resource_id else resource_id

        # EARLY visibility check - parse bounds and reject invisible/tiny elements
        # BEFORE running layout/interactivity filters (avoids processing 0x0 nodes)
        bounds_str = elem.attrib.get("bounds", "")
        if not bounds_str or "[" not in bounds_str:
            continue

        parts = bounds_str.replace("][", ",").strip("[]").split(",")
        if len(parts) != 4:
            continue
        try:
            x1, y1, x2, y2 = int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3])
        except (ValueError, IndexError):
            continue

        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(img_w, x2), min(img_h, y2)
        elem_w = x2 - x1
        elem_h = y2 - y1
        if elem_w < 4 or elem_h < 4:
            continue  # Invisible or too small to sample

        elem_area = elem_w * elem_h
        screen_area = img_w * img_h
        if screen_area > 0 and elem_area / screen_area > 0.8:
            continue

        # Semantic filters on confirmed-visible elements
        is_image = cls in IMAGE_CLASSES
        is_interactive = (elem.attrib.get("clickable", "false") == "true" or
                          elem.attrib.get("checkable", "false") == "true" or
                          elem.attrib.get("focusable", "false") == "true")
        has_description = bool(text or content_desc)
        is_layout_only = cls in LAYOUT_ONLY_CLASSES

        # the text child is checked separately as TextContrastCheck.
        # Checking the whole container produces meaningless contrast ratios.
        CONTAINER_WITH_TEXT_CLASSES = {"Button", "AppCompatButton", "MaterialButton"}
        if cls in CONTAINER_WITH_TEXT_CLASSES and not is_image:
            has_text_child = False
            for child in elem:
                child_cls = child.attrib.get("class", "").rsplit(".", 1)[-1] if "." in child.attrib.get("class", "") else child.attrib.get("class", "")
                if child_cls in ("TextView", "AppCompatTextView") or child.attrib.get("text", "").strip():
                    has_text_child = True
                    break
            if has_text_child:
                continue  # Text child is checked separately

        if is_layout_only and not has_description:
            continue
        if not is_interactive and not has_description and not is_image:
            continue

        # Crop to element bounds
        crop = img_array[y1:y2, x1:x2]

        # Subsample for speed (every 2nd pixel)
        pixels = crop[::2, ::2].reshape(-1, 3).astype(float)
        if len(pixels) < 10:
            continue

        # K-means(k=2) to separate foreground from background
        # Higher recall than quantization - LLM verification handles false positives
        try:
            kmeans = KMeans(n_clusters=2, random_state=0, n_init=1, max_iter=50)
            kmeans.fit(pixels)
            centers = kmeans.cluster_centers_
            counts = np.bincount(kmeans.labels_, minlength=2)
            bg_idx = np.argmax(counts)
            fg_idx = 1 - bg_idx
            bg_color = tuple(int(c) for c in centers[bg_idx])
            fg_color = tuple(int(c) for c in centers[fg_idx])
        except Exception:
            # Fallback: darkest/lightest pixels by luminance
            lum = np.array([0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2] for p in pixels])
            fg_color = tuple(int(c) for c in pixels[np.argmin(lum)])
            bg_color = tuple(int(c) for c in pixels[np.argmax(lum)])

        final_dist = np.sqrt(sum((a - b) ** 2 for a, b in zip(fg_color, bg_color)))
        if final_dist < 20:
            continue

        # Final check: if refined colors are still too similar, skip
        final_dist = np.sqrt(sum((a - b) ** 2 for a, b in zip(fg_color, bg_color)))
        if final_dist < 20:
            continue  # Sampling couldn't distinguish fg from bg

        ratio = calculate_contrast_ratio(fg_color, bg_color)

        elem_h = y2 - y1
        is_large_text = elem_h > 48  # ~18pt at standard density

        # Three-way check_type classification
        if text:
            check_type = "text"
            threshold = 3.0 if is_large_text else 4.5  # WCAG 1.4.3
        elif is_image:
            check_type = "image"
            threshold = 3.0  # WCAG 1.4.11
        else:
            check_type = "non-text"  # Interactive/described elements
            threshold = 3.0  # WCAG 1.4.11

        results.append({
            "element": text[:60] if text else (content_desc[:60] if content_desc else f"[{cls}]"),
            "element_id": short_id,
            "bounds": bounds_str,
            "fg_color_rgb": fg_color,
            "bg_color_rgb": bg_color,
            "fg_hex": "#{:02x}{:02x}{:02x}".format(*fg_color),
            "bg_hex": "#{:02x}{:02x}{:02x}".format(*bg_color),
            "contrast_ratio": round(ratio, 2),
            "passes_aa_normal": ratio >= 4.5,
            "passes_aa_large": ratio >= 3.0,
            "class": cls,
            "check_type": check_type,
            "threshold": threshold,
            "is_large_text": is_large_text,
        })

    return results


def extract_text_colors(image_path, xml_path=None):
    """
    Extract foreground (text) and background colors from a screenshot.
    If XML path is provided, uses UI elements to identify text.
    Otherwise, uses image analysis heuristics.
    
    Returns:
        List of contrast check objects with foreground/background color pairs
    """
    colors = extract_dominant_colors(image_path, n_colors=8)
    if not colors:
        return []
    
    # If we don't have XML data, make a best guess based on light/dark analysis
    # Usually the most contrasting colors are text and background
    
    colors.sort(key=lambda c: sum(c['rgb']) / 3)
    
    # Take the darkest and lightest colors as potential text/background pairs
    darkest = colors[0]
    lightest = colors[-1]
    
    # Assume darkest color is text on light background
    contrast_checks = []
    
    ratio = calculate_contrast_ratio(darkest['rgb'], lightest['rgb'])
    if ratio >= 2.0:  # Only include if there's some meaningful contrast
        contrast_checks.append({
            'element_id': 'main_text',
            'fg_color': darkest,
            'bg_color': lightest,
            'contrast_result': analyze_text_contrast(darkest['rgb'], lightest['rgb'])
        })
    
    # Also check for potential light text on dark background
    # This is common in apps with dark themes
    if len(colors) >= 3:
        second_darkest = colors[1]
        ratio = calculate_contrast_ratio(lightest['rgb'], second_darkest['rgb'])
        if ratio >= 2.0:
            contrast_checks.append({
                'element_id': 'inverse_text',
                'fg_color': lightest,
                'bg_color': second_darkest,
                'contrast_result': analyze_text_contrast(lightest['rgb'], second_darkest['rgb'])
            })
    
    return contrast_checks
