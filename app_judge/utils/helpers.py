#!/usr/bin/env python3
"""Small file, path and formatting helpers."""

import os
import re
import json
import random
import string
from datetime import datetime
from typing import Any, Dict, Optional, Union, List
from urllib.parse import urlparse

TIMESTAMP_FORMAT = "%Y-%m-%d_%H%M%S"
INVALID_FILENAME_CHARS = r'[\\/*?:"<>|]'

def ensure_dir_exists(directory: str) -> bool:
    """
    Ensure a directory exists, creating it if necessary.
    
    Args:
        directory: Path to directory
        
    Returns:
        bool: True if directory exists or was created
    """
    if not os.path.exists(directory):
        try:
            os.makedirs(directory)
            print(f"Created directory: {directory}")
            return True
        except Exception as e:
            print(f"Error creating directory {directory}: {e}")
            return False
    return True

def sanitize_filename(filename: str) -> str:
    """
    Sanitize a filename to remove invalid characters.
    
    Args:
        filename: String filename to sanitize
        
    Returns:
        str: Sanitized filename
    """
    return re.sub(INVALID_FILENAME_CHARS, '_', filename)

def get_current_timestamp() -> str:
    """
    Get a formatted timestamp for the current time.
    
    Returns:
        str: Formatted timestamp
    """
    return datetime.now().strftime(TIMESTAMP_FORMAT)

def load_json_file(file_path: str) -> Optional[Dict[str, Any]]:
    """
    Load and parse a JSON file with proper error handling.
    
    Args:
        file_path: Path to JSON file
        
    Returns:
        dict: Parsed JSON data or None if error
    """
    if not os.path.exists(file_path):
        print(f"File not found: {file_path}")
        return None
        
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        print(f"Invalid JSON in {file_path}: {e}")
        return None
    except Exception as e:
        print(f"Error loading JSON file {file_path}: {e}")
        return None

def save_json_file(data: Any, file_path: str) -> bool:
    """
    Save data as a JSON file with proper error handling.
    
    Args:
        data: Data to save
        file_path: Path where to save the file
        
    Returns:
        bool: True if successful
    """
    # Ensure the directory exists
    directory = os.path.dirname(file_path)
    if directory and not ensure_dir_exists(directory):
        return False
        
    try:
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
        return True
    except TypeError as e:
        print(f"Data cannot be serialized to JSON: {e}")
        return False
    except Exception as e:
        print(f"Error saving JSON file {file_path}: {e}")
        return False

def pluralize(count: int, singular: str, plural: Optional[str] = None) -> str:
    """
    Return singular or plural form of a word based on count.
    
    Args:
        count: Number of items
        singular: Singular form of word
        plural: Plural form of word (default: singular + 's')
        
    Returns:
        str: Appropriate form of word
    """
    if plural is None:
        plural = singular + 's'
    return singular if abs(count) == 1 else plural

def format_timestamp(timestamp: Union[datetime, float, str, None], format_string: str = "%Y-%m-%d %H:%M:%S") -> str:
    """Format timestamp to string."""
    if timestamp is None:
        return "N/A"
    
    try:
        if isinstance(timestamp, datetime):
            return timestamp.strftime(format_string)
        elif isinstance(timestamp, (int, float)):
            return datetime.fromtimestamp(timestamp).strftime(format_string)
        else:
            return "N/A"
    except Exception:
        return "N/A"

def format_duration(seconds: float) -> str:
    """Format duration in seconds to human readable string."""
    if seconds < 0:
        sign = "-"
        seconds = abs(seconds)
    else:
        sign = ""
    
    days = int(seconds // 86400)
    hours = int((seconds % 86400) // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    
    if days > 0:
        return f"{sign}{days}d {hours}h {minutes}m {secs}s"
    elif hours > 0:
        return f"{sign}{hours}h {minutes}m {secs}s"
    elif minutes > 0:
        return f"{sign}{minutes}m {secs}s"
    else:
        return f"{sign}{secs}s"

def format_percentage(value: Optional[float], decimals: int = 1) -> str:
    """Format value as percentage."""
    if value is None:
        return "N/A"
    try:
        return f"{value * 100:.{decimals}f}%"
    except (TypeError, ValueError):
        return "N/A"

def truncate_string(text: str, max_length: int, suffix: str = "...") -> str:
    """Truncate string to max length."""
    if len(text) <= max_length:
        return text
    if max_length <= len(suffix):
        return suffix
    return text[:max_length - len(suffix)] + suffix

def get_color_name(hex_color: str) -> str:
    """Get approximate color name from hex color."""
    color_map = {
        "#FF0000": "Red",
        "#00FF00": "Green", 
        "#0000FF": "Blue",
        "#FFFF00": "Yellow",
        "#FF00FF": "Magenta",
        "#00FFFF": "Cyan",
        "#000000": "Black",
        "#FFFFFF": "White",
        "#808080": "Gray",
        "#FFA500": "Orange",
        "#800080": "Purple",
        "#FFC0CB": "Pink",
        "#A52A2A": "Brown"
    }
    
    try:
        hex_color = hex_color.upper()
        if hex_color in color_map:
            return color_map[hex_color]
        
        r1 = int(hex_color[1:3], 16)
        g1 = int(hex_color[3:5], 16)
        b1 = int(hex_color[5:7], 16)
        
        min_distance = float('inf')
        closest_color = "Unknown"
        
        for hex_ref, name in color_map.items():
            r2 = int(hex_ref[1:3], 16)
            g2 = int(hex_ref[3:5], 16)
            b2 = int(hex_ref[5:7], 16)
            
            distance = ((r1-r2)**2 + (g1-g2)**2 + (b1-b2)**2) ** 0.5
            if distance < min_distance:
                min_distance = distance
                closest_color = name
        
        return closest_color
    except Exception:
        return "Unknown"

def calculate_average(values: List[float]) -> float:
    """Calculate average of values, ignoring None."""
    valid_values = [v for v in values if v is not None]
    if not valid_values:
        return 0.0
    return sum(valid_values) / len(valid_values)

def merge_dictionaries(dict1: Dict, dict2: Dict, deep: bool = False) -> Dict:
    """Merge two dictionaries."""
    result = dict1.copy()
    
    if not deep:
        result.update(dict2)
        return result
    
    for key, value in dict2.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = merge_dictionaries(result[key], value, deep=True)
        else:
            result[key] = value
    
    return result

def flatten_list(nested_list: List) -> List:
    """Flatten nested list."""
    flat_list = []
    for item in nested_list:
        if isinstance(item, list):
            flat_list.extend(flatten_list(item))
        else:
            flat_list.append(item)
    return flat_list

def unique_list_preserving_order(items: List) -> List:
    """Get unique items preserving order."""
    seen = set()
    unique = []
    for item in items:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique

def safe_division(numerator: float, denominator: float, default: float = 0.0) -> float:
    """Safely divide two numbers."""
    if denominator == 0:
        return default
    return numerator / denominator

def clamp_value(value: float, min_val: float, max_val: float) -> float:
    """Clamp value between min and max."""
    return max(min_val, min(value, max_val))

def is_valid_url(url: str) -> bool:
    """Check if URL is valid."""
    try:
        result = urlparse(url)
        return all([result.scheme in ['http', 'https'], result.netloc])
    except Exception:
        return False

def extract_domain_from_url(url: str) -> Optional[str]:
    """Extract domain from URL."""
    try:
        parsed = urlparse(url)
        return parsed.netloc
    except Exception:
        return None

def format_file_size(size_bytes: int) -> str:
    """Format file size in human readable format."""
    if size_bytes < 0:
        sign = "-"
        size_bytes = abs(size_bytes)
    else:
        sign = ""
    
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size_bytes < 1024.0:
            return f"{sign}{size_bytes:.1f} {unit}"
        size_bytes /= 1024.0
    return f"{sign}{size_bytes:.1f} PB"

def generate_unique_id(length: int = 8, prefix: str = "") -> str:
    """Generate unique ID."""
    chars = string.ascii_letters + string.digits
    unique_id = ''.join(random.choice(chars) for _ in range(length))
    return prefix + unique_id

def parse_boolean(value: Any) -> bool:
    """Parse various boolean representations."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.lower() in ['true', 'yes', '1', 'on']
    return False

def deep_get(dictionary: Dict, keys: str, default: Any = None, separator: str = '.') -> Any:
    """Get nested dictionary value."""
    if not isinstance(dictionary, dict):
        return default
    
    keys_list = keys.split(separator)
    value = dictionary
    
    for key in keys_list:
        if isinstance(value, dict) and key in value:
            value = value[key]
        else:
            return default
    
    return value

def deep_set(dictionary: Dict, keys: str, value: Any, separator: str = '.') -> None:
    """Set nested dictionary value."""
    keys_list = keys.split(separator)
    current = dictionary
    
    for key in keys_list[:-1]:
        if key not in current:
            current[key] = {}
        current = current[key]
    
    current[keys_list[-1]] = value

def remove_none_values(dictionary: Dict, deep: bool = False) -> Dict:
    """Remove None values from dictionary."""
    if not deep:
        return {k: v for k, v in dictionary.items() if v is not None}
    
    result = {}
    for k, v in dictionary.items():
        if v is not None:
            if isinstance(v, dict):
                v = remove_none_values(v, deep=True)
            result[k] = v
    
    return result
