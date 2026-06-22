#!/usr/bin/env python3
"""Thresholds and runtime defaults for App Judge quality metrics."""

# Category-specific default weight profiles.
# The LLM determines context-appropriate weights at runtime (Stage 3).
# These are fallbacks only, used when LLM weight determination fails.
CATEGORY_WEIGHTS = {
    'default': {
        'visual_design': 0.20,
        'navigation_clarity': 0.20,
        'accessibility': 0.20,
        'content_quality': 0.20,
        'overall_ux': 0.20
    },
    'productivity': {
        'visual_design': 0.15,
        'navigation_clarity': 0.30,
        'accessibility': 0.25,
        'content_quality': 0.15,
        'overall_ux': 0.15
    },
    'mental_health': {
        'visual_design': 0.15,
        'navigation_clarity': 0.15,
        'accessibility': 0.30,
        'content_quality': 0.20,
        'overall_ux': 0.20
    },
    'fitness': {
        'visual_design': 0.25,
        'navigation_clarity': 0.15,
        'accessibility': 0.25,
        'content_quality': 0.15,
        'overall_ux': 0.20
    },
    'cooking': {
        'visual_design': 0.25,
        'navigation_clarity': 0.20,
        'accessibility': 0.20,
        'content_quality': 0.20,
        'overall_ux': 0.15
    },
    'education': {
        'visual_design': 0.15,
        'navigation_clarity': 0.20,
        'accessibility': 0.25,
        'content_quality': 0.25,
        'overall_ux': 0.15
    },
}

METRICS_CONFIG = {
    'visual_design': {
        # Colour extraction parameters.
        'dominant_colors_k': 5,
        'similarity_method': 'CIEDE2000',
        'color_space': 'CIELAB',
        # Visual design quality bands.
        'quality_bands': {
            'excellent': 85,
            'good': 70,
            'fair': 55,
            'poor': 0
        },
        # Colour harmony thresholds.
        'min_consistency_score': 60,
        'color_diversity_min': 3,
        'color_diversity_max': 8
    },
    
    'navigation_clarity': {
        # Navigation complexity thresholds.
        'max_ok_path_depth': 20,
        'choice_complex_threshold': 9,  # Miller's 7±2 upper bound
        'input_burden_threshold': 2,
        # Evidence thresholds; scoring is handled elsewhere.
        'depth_perfect_threshold': 10,
        'depth_zero_threshold': 30
    },
    
    'accessibility': {
        # WCAG 2.1 contrast thresholds.
        'wcag_aa_normal': 4.5,
        'wcag_aaa_normal': 7.0,
        'wcag_aa_large': 3.0,
        'wcag_aaa_large': 4.5,
        'large_text_size': 18,
        # Quality bands
        'quality_bands': {
            'excellent': 90,
            'good': 70,
            'fair': 50,
            'poor': 0
        },
        'penalty_weight': 0.5,
        # ATF issue severity weights.
        'atf_severity_weights': {
            'ERROR': 1.0,
            'WARNING': 0.5,
            'INFO': 0.1
        }
    },
    
    'content_quality': {
        # Minimum text elements for content analysis.
        'min_text_elements': 5,
        # Quality bands
        'quality_bands': {
            'excellent': 85,
            'good': 70,
            'fair': 55,
            'poor': 0
        }
    },
    
    'overall_ux': {
        # Overall UX is LLM-scored.
        'quality_bands': {
            'excellent': 80,
            'good': 65,
            'fair': 50,
            'poor': 0
        }
    },
    
    # Overall quality score configuration
    'quality_score': {
        'quality_bands': {
            'excellent': 80,
            'good': 65,
            'fair': 50,
            'poor': 0
        }
    },
    
    # LLM configuration
    'llm': {
        'max_screenshots_per_assessment': 15,
        'batch_size': 5,
        'models': {
            'gpt': {
                'primary': 'gpt-5.4-nano'
            },
            'gemini': {
                'primary': 'gemini-2.0-flash'
            }
        },
        'max_retries': 3,
        'retry_delay': 2
    },
    
    # Screenshot selection parameters
    'screenshot_selection': {
        'max_screenshots': 15,
        'mandatory_types': ['home', 'navigation', 'settings'],
        'similarity_threshold': 0.85,  # Cluster screenshots above this similarity
        'exclude_types': ['loading', 'splash', 'outside_app', 'transition'],
        'priority_by_interactivity': True
    },
    
    # Shared analysis parameters.
    'analysis': {
        'exclude_activities': [
            'NexusLauncherActivity',
            'com.google.android.apps.nexuslauncher.NexusLauncherActivity',
            'com.android.launcher3.Launcher',
            'com.android.systemui'
        ],
        'cache_results': True,
        'use_llm_labels': True
    }
}


def get_config():
    """Get the current configuration."""
    return METRICS_CONFIG


def get_category_weights(category='default'):
    """Get dimension weights for a specific app category."""
    return CATEGORY_WEIGHTS.get(category, CATEGORY_WEIGHTS['default'])


def update_config(updates: dict):
    """Update configuration with provided values."""
    def deep_update(base_dict, update_dict):
        for key, value in update_dict.items():
            if isinstance(value, dict) and key in base_dict:
                deep_update(base_dict[key], value)
            else:
                base_dict[key] = value
    
    deep_update(METRICS_CONFIG, updates)


def reset_config():
    """Reset configuration to defaults."""
    global METRICS_CONFIG
    METRICS_CONFIG = get_config()
