#!/usr/bin/env python3
"""Path validation and HTML escaping helpers."""

import os
import html
from typing import Optional


def sanitize_path(user_path: str, base_dir: str) -> str:
    """
    Sanitize a user-provided path to prevent directory traversal attacks.
    
    Args:
        user_path: The path provided by user
        base_dir: The base directory that paths must be within
        
    Returns:
        str: Sanitized absolute path
        
    Raises:
        ValueError: If path would escape base directory
    """
    base_dir = os.path.abspath(base_dir)
    
    # If user_path is relative, join with base_dir
    if not os.path.isabs(user_path):
        full_path = os.path.join(base_dir, user_path)
    else:
        full_path = user_path
    
    # Resolve to absolute path (follows symlinks and resolves .. and .)
    abs_path = os.path.abspath(full_path)
    
    # Ensure the resolved path is within base_dir
    if not abs_path.startswith(base_dir + os.sep) and abs_path != base_dir:
        raise ValueError(f"Path traversal attempt detected: {user_path}")
    
    return abs_path


def escape_html(text: str) -> str:
    """
    Escape HTML special characters to prevent XSS attacks.
    
    Args:
        text: Text to escape
        
    Returns:
        str: HTML-escaped text
    """
    if not isinstance(text, str):
        text = str(text)
    
    return html.escape(text, quote=True)


def sanitize_filename(filename: str) -> str:
    """
    Sanitize a filename to remove potentially dangerous characters.
    
    Args:
        filename: The filename to sanitize
        
    Returns:
        str: Sanitized filename
    """
    filename = os.path.basename(filename)
    
    dangerous_chars = ['..', '/', '\\', '\x00', '<', '>', ':', '"', '|', '?', '*']
    for char in dangerous_chars:
        filename = filename.replace(char, '_')
    
    # Limit length
    max_length = 255
    if len(filename) > max_length:
        name, ext = os.path.splitext(filename)
        filename = name[:max_length - len(ext)] + ext
    
    return filename


def validate_api_key(api_key: Optional[str]) -> bool:
    """
    Validate that an API key looks reasonable (not empty, not containing obvious issues).
    
    Args:
        api_key: The API key to validate
        
    Returns:
        bool: True if API key appears valid
    """
    if not api_key:
        return False
    
    invalid_values = ['your-api-key-here', 'xxxx', 'YOUR_API_KEY', '<API_KEY>']
    if api_key.lower() in [v.lower() for v in invalid_values]:
        return False
    
    # Check minimum length (most API keys are at least 20 characters)
    if len(api_key) < 20:
        return False
    
    if any(char in api_key for char in [' ', '\n', '\t', '\r']):
        return False
    
    return True


def redact_api_key(api_key: str, visible_chars: int = 4) -> str:
    """
    Redact an API key for safe display in logs or error messages.
    
    Args:
        api_key: The API key to redact
        visible_chars: Number of characters to show at start and end
        
    Returns:
        str: Redacted API key (e.g., "sk-1234...5678")
    """
    if not api_key or len(api_key) <= visible_chars * 2:
        return "***"
    
    return f"{api_key[:visible_chars]}...{api_key[-visible_chars:]}"
