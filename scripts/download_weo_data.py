"""
Download WEO (World Economic Outlook) CSV files locally.
This script downloads recent WEO releases to avoid runtime download issues.
"""

import sys
from pathlib import Path
import os

# Add parent directory to path and change to project root
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))
os.chdir(project_root)

from src.utils.paths import setup_paths
from src.config.settings import WEO_DATA_DIR
setup_paths()

from weo import download
from datetime import datetime


def download_weo_files(years=None, releases=None):
    """
    Download WEO CSV files for specified years and releases.
    
    Args:
        years: List of years to download (default: 2020-2024)
        releases: List of releases to download (default: [1, 2] for April and October)
    """
    if years is None:
        current_year = datetime.now().year
        years = list(range(2020, current_year + 1))
    
    if releases is None:
        releases = [1, 2]  # April and October
    
    print("="*70)
    print("WEO Data Downloader")
    print("="*70)
    print(f"\nDownloading WEO files for years: {years}")
    print(f"Releases: {releases} (1=April, 2=October)\n")
    
    downloaded = []
    failed = []
    
    for year in years:
        for release in releases:
            try:
                print(f"Downloading WEO {year} Release {release} (April)" if release == 1 else f"WEO {year} Release {release} (October)...", end=" ")
                
                # Download the file
                path, url = download(year, release)
                path = Path(path)
                
                # Save to WEO data directory with our naming convention
                target_name = f"weo_{year}_{release}.csv"
                target_path = WEO_DATA_DIR / target_name
                
                # Move/copy to current directory with our naming
                if path != target_path:
                    if target_path.exists():
                        print(f"✓ (already exists)")
                    else:
                        import shutil
                        shutil.move(str(path), str(target_path))
                        print(f"✓ Saved as {target_name}")
                else:
                    print(f"✓")
                
                downloaded.append((year, release))
                
            except Exception as e:
                print(f"✗ Failed: {e}")
                failed.append((year, release))
    
    print("\n" + "="*70)
    print("SUMMARY")
    print("="*70)
    print(f"✓ Successfully downloaded: {len(downloaded)} files")
    if failed:
        print(f"✗ Failed: {len(failed)} files")
        for year, release in failed:
            print(f"  - WEO {year} Release {release}")
    
    print(f"\nFiles saved in: {WEO_DATA_DIR.absolute()}")
    print("\nYou can now use the WEO tools without runtime downloads!")


if __name__ == "__main__":
    # Download recent years (2020-2024) with both releases
    download_weo_files()

