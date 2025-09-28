# ddupes - Duplicate Directory Finder

A Python script to find duplicate directories by comparing file names first, then content hashes. This tool efficiently identifies directories that have the same structure and content, helping you clean up duplicate data.

## Features

- **Two-stage comparison**: First compares directory structure and file names, then content hashes only for matching structures
- **Parallel processing**: Uses multiple threads for file hashing to improve performance
- **Flexible exclusion**: Supports glob patterns to exclude specific files and directories
- **Comprehensive progress reporting**: Shows detailed progress through all stages with percentages, rates, and ETA
- **Comprehensive output**: Reports both exact duplicates and name-only duplicates with content differences

## Installation

1. Clone or download this repository
2. Create a virtual environment:
   ```bash
   python3 -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Usage

### Basic Usage

```bash
python main.py /path/to/directory1 /path/to/directory2
```

### Command Line Options

- `--exclude PATTERNS`: Colon-separated glob patterns to exclude (default: `@eaDir:._*:Thumbs.db:.Trash-*:.Spotlight-V100:*venv*`)
- `--min-files N`: Only consider directories with at least N files (default: 0)
- `--jobs N`: Number of parallel workers for hashing (default: CPU count)
- `--log-interval SECONDS`: Progress log interval (default: 5.0)

### Examples

```bash
# Find duplicates in a single directory tree
python main.py /home/user/documents

# Find duplicates across multiple directories
python main.py /backup1 /backup2 /backup3

# Exclude specific patterns
python main.py --exclude "*.tmp:*cache*" /path/to/scan

# Only consider directories with at least 10 files
python main.py --min-files 10 /path/to/scan

# Use 8 parallel workers
python main.py --jobs 8 /path/to/scan
```

## Progress Reporting

The script provides detailed progress information throughout execution:

```
Scanned tree: 150 directories, 1200 immediate files
Excludes: @eaDir ._* Thumbs.db .Trash-* .Spotlight-V100 *venv*
Starting duplicate detection process...
Stage 1: Computing name-only digests for 150 directories...
[2024-01-15 14:30:25] name-digests 1250/1500 (83.3%) rate=45.2/s ETA=6s
Stage 1 complete: Found 5 name-duplicate candidate groups
Directories in candidates: 25
Stage 2: Hashing 500 files (content) across candidate groups...
Using 8 parallel workers for file hashing...
[2024-01-15 14:30:30] files 400/500 (80.0%) rate=25.3/s ETA=4s
Stage 3: Computing content digests for 25 candidate directories...
[2024-01-15 14:30:35] dir-content 20/25 (80.0%) rate=8.1/s ETA=1s
Stage 4: Analyzing results and generating report...
Analysis complete: Found 2 true duplicate groups and 1 name-only groups
```

## Output

The script provides two types of results:

### True Duplicates
Directories that have identical file structure AND identical content:
```
=== TRUE DUPLICATE group (names+content match) files=15 approx_size=2048576 bytes copies=3 ===
/path/to/dir1
/path/to/dir2
/path/to/dir3
```

### Name-Only Duplicates
Directories with the same file structure but different content:
```
=== NAME-DUPLICATE group #1 (same filenames/structure) — CONTENT MISMATCH across 2 variants; dirs=4, files=10 ===
  -- variant content_digest=abc123...  copies=2
     /path/to/dir1
     /path/to/dir2
  -- variant content_digest=def456...  copies=2
     /path/to/dir3
     /path/to/dir4
```

## Testing

Run the test suite to verify functionality:

```bash
# Run all tests
python run_tests.py

# Or run tests directly
python -m unittest test_ddupes -v
```

The test suite includes:
- Exact duplicate detection
- Name-only duplicate detection
- Exclude pattern functionality
- Edge cases (empty directories, missing directories)
- Integration tests

## How It Works

The script operates in 4 distinct stages with detailed progress reporting:

1. **Stage 1 - Directory Scanning & Name Structure Comparison**: 
   - Recursively scans all specified directories, building a tree structure
   - Applies exclude patterns to skip unwanted files and directories
   - Creates a hash based on directory structure and file names only
   - Groups directories with identical name structures

2. **Stage 2 - Content Hashing**: 
   - For candidate groups, computes content hashes of all files in parallel
   - Shows progress with file count, percentage, rate, and ETA

3. **Stage 3 - Content Digest Computation**: 
   - Computes final content digests for candidate directories
   - Shows progress through the directory processing

4. **Stage 4 - Analysis & Reporting**: 
   - Categorizes results as true duplicates or name-only duplicates
   - Generates comprehensive report with summary statistics

## Performance

- Uses BLAKE2b for fast, secure hashing
- Parallel file processing for better performance on multi-core systems
- Memory-efficient streaming for large files
- Progress reporting for long-running operations

## Requirements

- Python 3.6+
- No external dependencies (uses only standard library)

## License

This project is open source. Feel free to use and modify as needed.

## Contributing

1. Fork the repository
2. Create a feature branch
3. Add tests for new functionality
4. Ensure all tests pass
5. Submit a pull request
