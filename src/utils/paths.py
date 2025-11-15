"""
Path utilities to avoid repeated sys.path manipulation.

This module ensures the project root is in Python path and provides
utilities for working with project paths.
"""
import sys
from pathlib import Path


def setup_paths() -> None:
    """
    Ensure project root is in Python path.
    
    This should be called at the start of any script that needs to
    import from the src package.
    """
    project_root = Path(__file__).parent.parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))


def get_project_root() -> Path:
    """Get the project root directory."""
    return Path(__file__).parent.parent.parent


def get_data_dir() -> Path:
    """Get the data directory path."""
    from src.config.settings import DATA_DIR
    return DATA_DIR


def get_weo_data_dir() -> Path:
    """Get the WEO data directory path."""
    from src.config.settings import WEO_DATA_DIR
    return WEO_DATA_DIR

