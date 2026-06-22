#!/usr/bin/env python3
"""
File operations utility module.
Handles all file I/O operations to maintain MVC separation.
"""

import os
import shutil
import logging
import json
import tempfile
from pathlib import Path
from typing import List, Optional, Dict, Any

logger = logging.getLogger(__name__)

def ensure_directory_exists(directory):
    """Create directory if it doesn't exist."""
    try:
        if not os.path.exists(directory):
            os.makedirs(directory)
        return True
    except Exception as e:
        logger.error(f"Error creating directory {directory}: {e}")
        return False

def copy_resource_files(source_files, output_dir):
    """
    Copy resource files to the output directory.
    
    Args:
        source_files: List of tuples (source_path, destination_subpath)
        output_dir: Base output directory
        
    Returns:
        dict: Mapping of resource types to their destination paths
    """
    resource_paths = {}
    
    for source_path, dest_subpath in source_files:
        try:
            if os.path.exists(source_path):
                dest_path = os.path.join(output_dir, dest_subpath)
                ensure_directory_exists(os.path.dirname(dest_path))
                shutil.copy2(source_path, dest_path)
                
                # Store the path for return
                resource_name = os.path.basename(dest_subpath).split('.')[0]
                resource_paths[resource_name] = dest_subpath
                
                logger.info(f"Copied resource: {source_path} -> {dest_path}")
            else:
                logger.warning(f"Resource file not found: {source_path}")
        except Exception as e:
            logger.error(f"Error copying resource {source_path}: {e}")
    
    return resource_paths

def write_css_file(css_content, output_path):
    """
    Write CSS content to a file.
    
    Args:
        css_content: CSS content as string
        output_path: Full path to write the CSS file
    """
    ensure_directory_exists(os.path.dirname(output_path))
    with open(output_path, 'w') as f:
        f.write(css_content)
    logger.info(f"Created CSS file: {output_path}")

def write_html_file(html_content, output_path):
    """
    Write HTML content to a file.
    
    Args:
        html_content: HTML content as string
        output_path: Full path to write the HTML file
    """
    ensure_directory_exists(os.path.dirname(output_path))
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(html_content)
    logger.info(f"Created HTML report: {output_path}")

def prepare_report_resources(output_dir):
    """
    Prepare all necessary resources for the report.
    
    Args:
        output_dir: Output directory for the report
        
    Returns:
        dict: Paths to created resources
    """
    resources = {}
    
    css_dir = os.path.join(output_dir, 'css')
    img_dir = os.path.join(output_dir, 'img')
    ensure_directory_exists(css_dir)
    ensure_directory_exists(img_dir)
    
    # Define resource files to copy
    current_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(current_dir)
    
    resource_files = [
        # (source_path, destination_subpath)
        (os.path.join(project_root, 'views', 'styles', 'dashboard.css'), 'css/dashboard.css'),
        (os.path.join(project_root, 'views', 'styles', 'navigation.css'), 'css/navigation.css'),
        (os.path.join(project_root, 'views', 'styles', 'nhs_logo.png'), 'img/nhs_logo.png'),
    ]
    
    # Copy resources
    copied_resources = copy_resource_files(resource_files, output_dir)
    
    resources['css_dir'] = css_dir
    resources['img_dir'] = img_dir
    resources.update(copied_resources)
    
    return resources

def read_json_file(filepath: str) -> Optional[Dict]:
    """Read JSON file and return parsed content."""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, Exception) as e:
        logger.error(f"Error reading JSON file {filepath}: {e}")
        return None

def write_json_file(filepath: str, data: Dict) -> bool:
    """Write data to JSON file."""
    try:
        ensure_directory_exists(os.path.dirname(filepath))
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
        return True
    except Exception as e:
        logger.error(f"Error writing JSON file {filepath}: {e}")
        return False

def read_xml_file(filepath: str) -> Optional[str]:
    """Read XML file and return content as string."""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            return f.read()
    except Exception as e:
        logger.error(f"Error reading XML file {filepath}: {e}")
        return None

def get_screenshot_paths(directory: str) -> List[str]:
    """Get all screenshot paths from directory."""
    if not os.path.exists(directory):
        return []
    
    screenshots = []
    for filename in os.listdir(directory):
        if filename.lower().endswith(('.png', '.jpg', '.jpeg')):
            screenshots.append(os.path.join(directory, filename))
    return screenshots

def get_relative_path(full_path: str, base_path: str) -> str:
    """Get relative path from base path."""
    try:
        return os.path.relpath(full_path, base_path)
    except ValueError:
        return full_path

def safe_file_read(filepath: str, encoding: str = 'utf-8') -> Optional[str]:
    """Safely read file content."""
    try:
        with open(filepath, 'r', encoding=encoding) as f:
            return f.read()
    except Exception as e:
        logger.error(f"Error reading file {filepath}: {e}")
        return None

def safe_file_write(filepath: str, content: str, encoding: str = 'utf-8') -> bool:
    """Safely write content to file."""
    try:
        ensure_directory_exists(os.path.dirname(filepath))
        with open(filepath, 'w', encoding=encoding) as f:
            f.write(content)
        return True
    except Exception as e:
        logger.error(f"Error writing file {filepath}: {e}")
        return False

def validate_file_path(filepath: Optional[str]) -> bool:
    """Validate file path for security."""
    if not filepath:
        return False
    
    try:
        if '\0' in filepath:
            return False
        
        if '..' in filepath:
            return False
        
        if len(filepath) > 255:
            return False
        
        return True
    except Exception:
        return False

def get_file_extension(filepath: str) -> str:
    """Get file extension."""
    return Path(filepath).suffix

def copy_file_safe(source: str, destination: str) -> bool:
    """Safely copy file."""
    try:
        if os.path.exists(source):
            shutil.copy2(source, destination)
            return True
        return False
    except Exception as e:
        logger.error(f"Error copying file {source} to {destination}: {e}")
        return False

def move_file_safe(source: str, destination: str) -> bool:
    """Safely move file."""
    try:
        if os.path.exists(source):
            shutil.move(source, destination)
            return True
        return False
    except Exception as e:
        logger.error(f"Error moving file {source} to {destination}: {e}")
        return False

def delete_file_safe(filepath: str) -> bool:
    """Safely delete file."""
    try:
        if os.path.exists(filepath):
            os.remove(filepath)
        return True
    except Exception as e:
        logger.error(f"Error deleting file {filepath}: {e}")
        return False

def list_files_in_directory(directory: str, extension: str = None, recursive: bool = False) -> List[str]:
    """List files in directory with optional filter."""
    if not os.path.exists(directory):
        return []
    
    files = []
    if recursive:
        for root, _, filenames in os.walk(directory):
            for filename in filenames:
                if extension is None or filename.endswith(extension):
                    files.append(os.path.join(root, filename))
    else:
        for filename in os.listdir(directory):
            filepath = os.path.join(directory, filename)
            if os.path.isfile(filepath):
                if extension is None or filename.endswith(extension):
                    files.append(filepath)
    
    return files

def get_file_size(filepath: str) -> int:
    """Get file size in bytes."""
    try:
        return os.path.getsize(filepath)
    except Exception:
        return -1

def get_file_modified_time(filepath: str) -> Optional[float]:
    """Get file modification time."""
    try:
        return os.path.getmtime(filepath)
    except Exception:
        return None

def create_temp_file(suffix: str = '', prefix: str = '') -> str:
    """Create temporary file and return path."""
    fd, path = tempfile.mkstemp(suffix=suffix, prefix=prefix)
    os.close(fd)
    return path

def cleanup_temp_files(temp_files: List[str]) -> None:
    """Clean up temporary files."""
    for temp_file in temp_files:
        try:
            if os.path.exists(temp_file):
                os.remove(temp_file)
        except Exception as e:
            logger.error(f"Error cleaning up temp file {temp_file}: {e}")