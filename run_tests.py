#!/usr/bin/env python3
"""
Simple test runner for ddupes
"""

import sys
import subprocess
from pathlib import Path


def main():
    """Run the test suite"""
    script_dir = Path(__file__).parent

    # Activate virtual environment if it exists
    venv_python = script_dir / "venv" / "bin" / "python"
    if venv_python.exists():
        python_cmd = str(venv_python)
    else:
        python_cmd = sys.executable

    # Run tests
    cmd = [python_cmd, "-m", "unittest", "test_ddupes", "-v"]

    print("Running ddupes test suite...")
    print(f"Using Python: {python_cmd}")
    print("-" * 50)

    result = subprocess.run(cmd, cwd=script_dir)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
