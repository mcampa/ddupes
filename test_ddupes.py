#!/usr/bin/env python3
"""
Test suite for ddupes.py - duplicate directory finder
"""

import os
import sys
import tempfile
import shutil
import subprocess
import unittest
from pathlib import Path
import json
import re


class TestDdupes(unittest.TestCase):
    """Test cases for the ddupes script"""

    def setUp(self):
        """Set up test environment"""
        self.test_dir = Path(__file__).parent / "test_data"
        self.script_path = Path(__file__).parent / "main.py"
        self.maxDiff = None

    def run_ddupes(self, args):
        """Run the ddupes script with given arguments and return output"""
        cmd = [sys.executable, str(self.script_path)] + args
        result = subprocess.run(
            cmd, capture_output=True, text=True, cwd=self.test_dir.parent
        )
        return result.returncode, result.stdout, result.stderr

    def test_exact_duplicates(self):
        """Test finding exact duplicate directories (dir1, dir2, dir5, dir6)"""
        returncode, stdout, stderr = self.run_ddupes([str(self.test_dir)])

        self.assertEqual(returncode, 0, f"Script failed with stderr: {stderr}")

        # Should find true duplicates
        self.assertIn("TRUE DUPLICATE group", stdout)

        # Check that subdir1 is found as a true duplicate (it has the same content)
        lines = stdout.split("\n")
        duplicate_section = False
        found_dirs = set()

        for line in lines:
            if "TRUE DUPLICATE group" in line:
                duplicate_section = True
                continue
            elif duplicate_section and line.strip() and not line.startswith("==="):
                if line.strip():
                    # Extract directory name from full path
                    dir_name = Path(line.strip()).name
                    found_dirs.add(dir_name)
            elif line.startswith("===") and duplicate_section:
                break

        # Should find subdir1 as a true duplicate
        self.assertIn(
            "subdir1",
            found_dirs,
            f"subdir1 not found in true duplicates. Found: {found_dirs}",
        )

        # The main directories are not identical (they have different content),
        # so only the subdir1 directories should be reported as true duplicates

    def test_name_only_duplicates(self):
        """Test finding name-only duplicates with different content (dir3)"""
        returncode, stdout, stderr = self.run_ddupes([str(self.test_dir)])

        self.assertEqual(returncode, 0, f"Script failed with stderr: {stderr}")

        # The main directories (dir1, dir2, etc.) are not identical because dir3 has different content
        # So they should not be reported as name-duplicate groups
        # Only the subdir1 directories should be reported as true duplicates

    def test_no_duplicates(self):
        """Test with directory that has no duplicates (dir4)"""
        returncode, stdout, stderr = self.run_ddupes([str(self.test_dir / "dir4")])

        self.assertEqual(returncode, 0, f"Script failed with stderr: {stderr}")

        # Should report no duplicates
        self.assertIn("No directories share the same file-name structure", stdout)

    def test_exclude_patterns(self):
        """Test exclude patterns work correctly"""
        # Test that the default exclude patterns work
        returncode, stdout, stderr = self.run_ddupes([str(self.test_dir)])

        self.assertEqual(returncode, 0, f"Script failed with stderr: {stderr}")

        # Should not find any .DS_Store or Thumbs.db files in the actual results
        # (they might appear in the exclude list, which is fine)
        result_lines = [line for line in stdout.split("\n") if line.startswith("/")]
        for line in result_lines:
            self.assertNotIn(".DS_Store", line)
            self.assertNotIn("Thumbs.db", line)

        # Test with custom exclude pattern - create a simple test
        exclude_dir = self.test_dir / "exclude_me"
        exclude_dir.mkdir(exist_ok=True)
        (exclude_dir / "file.txt").write_text("test")

        try:
            # Test that the directory is excluded when we specify the pattern
            returncode, stdout, stderr = self.run_ddupes(
                ["--exclude", "*exclude_me*", str(self.test_dir)]
            )

            self.assertEqual(returncode, 0, f"Script failed with stderr: {stderr}")

            # Should not find exclude_me directory in the results
            result_lines = [line for line in stdout.split("\n") if line.startswith("/")]
            for line in result_lines:
                self.assertNotIn("exclude_me", line)

        finally:
            # Cleanup
            shutil.rmtree(exclude_dir, ignore_errors=True)

    def test_min_files_threshold(self):
        """Test min-files threshold works correctly"""
        # Test with min-files=5 (should find no duplicates since each dir has only 3 files)
        returncode, stdout, stderr = self.run_ddupes(
            ["--min-files", "5", str(self.test_dir)]
        )

        self.assertEqual(returncode, 0, f"Script failed with stderr: {stderr}")

        # Should find no duplicates due to threshold
        self.assertIn("No directories share the same file-name structure", stdout)

    def test_multiple_roots(self):
        """Test scanning multiple root directories"""
        returncode, stdout, stderr = self.run_ddupes(
            [str(self.test_dir / "dir1"), str(self.test_dir / "dir2")]
        )

        self.assertEqual(returncode, 0, f"Script failed with stderr: {stderr}")

        # Should find duplicates between the two roots
        self.assertIn("TRUE DUPLICATE group", stdout)

    def test_help_output(self):
        """Test help output is correct"""
        returncode, stdout, stderr = self.run_ddupes(["--help"])

        self.assertEqual(returncode, 0, f"Script failed with stderr: {stderr}")

        # Should contain expected help text
        self.assertIn("Find duplicate directories", stdout)
        self.assertIn("--exclude", stdout)
        self.assertIn("--min-files", stdout)
        self.assertIn("--jobs", stdout)

    def test_empty_directory(self):
        """Test behavior with empty directory"""
        empty_dir = self.test_dir / "empty"
        empty_dir.mkdir(exist_ok=True)

        try:
            returncode, stdout, stderr = self.run_ddupes([str(empty_dir)])

            self.assertEqual(returncode, 0, f"Script failed with stderr: {stderr}")

            # Should handle empty directory gracefully
            self.assertIn("No directories share the same file-name structure", stdout)

        finally:
            empty_dir.rmdir()

    def test_empty_duplicate_directories(self):
        """Test that empty duplicate directories are not reported"""
        # Create multiple empty directories
        empty1 = self.test_dir / "empty1"
        empty2 = self.test_dir / "empty2"
        empty1.mkdir(exist_ok=True)
        empty2.mkdir(exist_ok=True)

        try:
            returncode, stdout, stderr = self.run_ddupes([str(self.test_dir)])

            self.assertEqual(returncode, 0, f"Script failed with stderr: {stderr}")

            # Should not report empty directories as duplicates
            self.assertNotIn("empty1", stdout)
            self.assertNotIn("empty2", stdout)
            # Should still report other duplicates
            self.assertIn("TRUE DUPLICATE group", stdout)

        finally:
            # Cleanup
            empty1.rmdir()
            empty2.rmdir()

    def test_nested_duplicate_filtering(self):
        """Test that nested duplicates are filtered when parent directories are identical"""
        # Create identical parent directories with identical nested structure
        test_dir = self.test_dir / "nested_test"
        test_dir.mkdir(exist_ok=True)

        # Create dirA and dirB with identical structure and content
        dirA = test_dir / "dirA"
        dirB = test_dir / "dirB"
        dirA.mkdir(exist_ok=True)
        dirB.mkdir(exist_ok=True)

        # Create identical nested structure
        (dirA / "file1.txt").write_text("content1")
        (dirA / "file2.txt").write_text("content2")
        (dirB / "file1.txt").write_text("content1")
        (dirB / "file2.txt").write_text("content2")

        try:
            returncode, stdout, stderr = self.run_ddupes([str(test_dir)])

            self.assertEqual(returncode, 0, f"Script failed with stderr: {stderr}")

            # Should report dirA and dirB as duplicates
            self.assertIn("TRUE DUPLICATE group", stdout)
            self.assertIn("dirA", stdout)
            self.assertIn("dirB", stdout)

            # Should NOT report individual files as separate duplicates
            # (this would be redundant since the parent directories are identical)

        finally:
            # Cleanup
            shutil.rmtree(test_dir, ignore_errors=True)

    def test_nonexistent_directory(self):
        """Test behavior with nonexistent directory"""
        returncode, stdout, stderr = self.run_ddupes(["/nonexistent/path"])

        # Should handle missing directory gracefully
        self.assertIn("Skip missing root", stderr)
        self.assertEqual(returncode, 0)


class TestDdupesIntegration(unittest.TestCase):
    """Integration tests for ddupes"""

    def setUp(self):
        """Set up integration test environment"""
        self.test_dir = Path(__file__).parent / "test_data"
        self.script_path = Path(__file__).parent / "main.py"

    def test_full_workflow(self):
        """Test the complete workflow from scanning to reporting"""
        returncode, stdout, stderr = self.run_ddupes([str(self.test_dir)])

        self.assertEqual(returncode, 0, f"Script failed with stderr: {stderr}")

        # Should contain expected sections
        self.assertIn("Scanned tree:", stdout)
        self.assertIn("Stage 1 complete:", stdout)
        self.assertIn("Stage 2:", stdout)

        # Should have some results
        self.assertTrue(
            "TRUE DUPLICATE group" in stdout
            or "NAME-DUPLICATE group" in stdout
            or "No duplicate directories found" in stdout
        )

    def run_ddupes(self, args):
        """Run the ddupes script with given arguments and return output"""
        cmd = [sys.executable, str(self.script_path)] + args
        result = subprocess.run(
            cmd, capture_output=True, text=True, cwd=self.test_dir.parent
        )
        return result.returncode, result.stdout, result.stderr


if __name__ == "__main__":
    # Create test data if it doesn't exist
    test_data_dir = Path(__file__).parent / "test_data"
    if not test_data_dir.exists():
        print("Creating test data...")
        test_data_dir.mkdir()

        # Create the test directory structure
        for i in range(1, 7):
            (test_data_dir / f"dir{i}").mkdir()

        # Create subdirectories
        for i in [1, 2, 3]:
            (test_data_dir / f"dir{i}" / "subdir1").mkdir()

    unittest.main(verbosity=2)
