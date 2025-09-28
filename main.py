#!/usr/bin/env python3
import argparse, fnmatch, os, sys, time
from pathlib import Path
from collections import defaultdict, deque
import hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed

# ------------------------- CLI -------------------------
p = argparse.ArgumentParser(
    description="Find duplicate directories (names first, then content)."
)
p.add_argument("roots", nargs="+", help="Root directories to scan")
p.add_argument(
    "--exclude",
    default="@eaDir:._*:Thumbs.db:.Trash-*:.Spotlight-V100:*venv*:*SOFTWARE*",
    help="Colon-separated glob patterns to exclude (match on names and paths)",
)
p.add_argument(
    "--min-files",
    type=int,
    default=0,
    help="Only consider dirs with >= this many files (total, recursive)",
)
p.add_argument(
    "--jobs",
    type=int,
    default=max(1, (os.cpu_count() or 2)),
    help="Parallel workers for hashing files",
)
p.add_argument(
    "--log-interval", type=float, default=5.0, help="Progress log interval in seconds"
)
args = p.parse_args()

roots = [Path(r).resolve() for r in args.roots]
excludes = [pat for pat in args.exclude.split(":") if pat]


def is_excluded(name: str, relpath: str) -> bool:
    # Match on basename or anywhere in the relative path
    if any(fnmatch.fnmatch(name, pat) for pat in excludes):
        return True
    return any(fnmatch.fnmatch(relpath, f"*{pat}*") for pat in excludes)


# -------------------- Walk once, build graph --------------------
children = defaultdict(list)  # dir -> [child_dir, ...]
files_immediate = defaultdict(list)  # dir -> [Path(file), ...]
all_dirs = set()

for root in roots:
    if not root.exists():
        print(f"Skip missing root: {root}", file=sys.stderr)
        continue
    for cur, subdirs, filenames in os.walk(root, followlinks=False):
        cur_p = Path(cur)

        # prune excluded subdirs in-place
        kept = []
        for d in subdirs:
            rp = str((cur_p / d).relative_to(root))
            if not is_excluded(d, rp):
                kept.append(d)
        subdirs[:] = kept

        # record dir if not excluded
        rp_cur = str(cur_p.relative_to(root))
        if not is_excluded(cur_p.name, rp_cur):
            all_dirs.add(cur_p)

        # record child dirs
        for d in subdirs:
            child = cur_p / d
            children[cur_p].append(child)

        # record files
        for f in filenames:
            rp = str((cur_p / f).relative_to(root))
            if not is_excluded(f, rp):
                files_immediate[cur_p].append(cur_p / f)

# ensure deterministic order for children/files
for d in list(children.keys()):
    children[d].sort()
for d in list(files_immediate.keys()):
    files_immediate[d].sort()

dirs_sorted_by_depth = sorted(all_dirs, key=lambda p: len(p.parts), reverse=True)
total_dirs = len(all_dirs)
total_files = sum(len(v) for v in files_immediate.values())
print(f"Scanned tree: {total_dirs} directories, {total_files} immediate files")
print("Excludes:", " ".join(excludes))
print(f"Starting duplicate detection process...")

# -------------------- Stage 1: name-only digest bottom-up --------------------
name_digest = {}
total_filecount = {}  # recursive file count per dir


def blake():
    return hashlib.blake2b(digest_size=32)


print(f"Stage 1: Computing name-only digests for {total_dirs} directories...")
start = time.time()
for i, d in enumerate(dirs_sorted_by_depth, 1):
    # compute recursive file count
    cnt = len(files_immediate.get(d, []))
    for c in children.get(d, []):
        cnt += total_filecount.get(c, 0)
    total_filecount[d] = cnt

    # compute name-only digest (structure + filenames, not content)
    entries = []
    # files: (kind=0, name)
    for f in files_immediate.get(d, []):
        entries.append((0, f.name))
    # dirs: (kind=1, name, child_name_digest)
    for c in children.get(d, []):
        entries.append(
            (1, c.name, bytes.fromhex(name_digest[c]))
            if c in name_digest
            else (1, c.name, b"")
        )
    entries.sort(key=lambda t: (t[1], t[0]))

    h = blake()
    for e in entries:
        if e[0] == 0:
            h.update(b"F\0")
            h.update(e[1].encode(errors="surrogateescape"))
        else:
            h.update(b"D\0")
            h.update(e[1].encode(errors="surrogateescape"))
            h.update(b"\0")
            h.update(e[2])
    name_digest[d] = h.hexdigest()

    # minimal heartbeat
    if (
        args.log_interval
        and (time.time() - start) >= args.log_interval
        and i % 2500 == 0
    ):
        elapsed = time.time() - start
        rate = i / max(1e-6, elapsed)
        eta = int((total_dirs - i) / max(1e-6, rate))
        print(
            f"[{time.strftime('%F %T')}] name-digests {i}/{total_dirs} ({i/total_dirs*100:.1f}%) rate={rate:.1f}/s ETA={eta}s"
        )
        start = time.time()

# Group by name structure (only dirs meeting min-files threshold)
name_groups = defaultdict(list)
for d, nd in name_digest.items():
    if total_filecount.get(d, 0) >= args.min_files:
        name_groups[nd].append(d)

candidate_groups = [g for g in name_groups.values() if len(g) > 1]
cand_dirs = set(x for g in candidate_groups for x in g)
print(
    f"Stage 1 complete: Found {len(candidate_groups)} name-duplicate candidate groups"
)
print(f"Directories in candidates: {len(cand_dirs)}")

if not candidate_groups:
    print("No directories share the same file-name structure. Done.")
    sys.exit(0)

# -------------------- Stage 2 prep: gather files to hash --------------------
# Collect unique files under all candidate dirs (using child graph)
files_to_hash = set()


def collect_files_under(d: Path):
    # DFS using children/files maps gathered earlier
    stack = [d]
    while stack:
        cur = stack.pop()
        for f in files_immediate.get(cur, []):
            files_to_hash.add(f)
        stack.extend(children.get(cur, []))


for d in cand_dirs:
    collect_files_under(d)

files_to_hash = sorted(files_to_hash)
print(
    f"Stage 2: Hashing {len(files_to_hash)} files (content) across candidate groups..."
)
print(f"Using {args.jobs} parallel workers for file hashing...")

# -------------------- Stage 2: hash files (parallel) --------------------
CHUNK = 8 * 1024 * 1024


def hash_file(path: Path):
    h = hashlib.blake2b(digest_size=32)
    size = 0
    try:
        with path.open("rb", buffering=0) as f:
            while True:
                b = f.read(CHUNK)
                if not b:
                    break
                size += len(b)
                h.update(b)
        return (path, h.hexdigest(), size, None)
    except Exception as e:
        return (path, None, -1, repr(e))


file_hash = {}
file_size = {}
start = time.time()
nextlog = (
    start + args.log_interval
    if hasattr(args, "log_interval")
    else start + args.log_interval
)

with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
    futs = [pool.submit(hash_file, p) for p in files_to_hash]
    done = 0
    for fu in as_completed(futs):
        pth, hh, sz, err = fu.result()
        if hh is not None:
            file_hash[pth] = hh
            file_size[pth] = sz
        else:
            # mark unreadable uniquely so they don't falsely match
            file_hash[pth] = f"UNREADABLE:{err}"
            file_size[pth] = -1
        done += 1
        now = time.time()
        if now >= nextlog:
            rate = done / max(1e-6, now - start)
            rem = len(files_to_hash) - done
            eta = int(rem / max(1e-6, rate))
            print(
                f"[{time.strftime('%F %T')}] files {done}/{len(files_to_hash)} ({done/len(files_to_hash)*100:.1f}%) rate={rate:.1f}/s ETA={eta}s"
            )
            nextlog = now + args.log_interval

# -------------------- Stage 2b: directory content digest bottom-up --------------------
content_digest = {}
byte_sum = {}

dirs_needed = sorted(cand_dirs, key=lambda p: len(p.parts), reverse=True)
print(
    f"Stage 3: Computing content digests for {len(dirs_needed)} candidate directories..."
)


def hex_or_bytes(hs: str) -> bytes:
    if hs.startswith("UNREADABLE:"):
        return hs.encode()
    return bytes.fromhex(hs)


for i, d in enumerate(dirs_needed, 1):
    entries = []
    bsum = 0

    # files
    for f in files_immediate.get(d, []):
        hh = file_hash.get(f)
        if hh is None:
            # file outside candidate closure or pruned (shouldn't happen), skip
            continue
        sz = file_size.get(f, 0)
        if sz > 0:
            bsum += sz
        entries.append((0, f.name, hex_or_bytes(hh), sz))

    # child dirs
    for c in children.get(d, []):
        if c in cand_dirs:
            hh = content_digest.get(c)
            entries.append((1, c.name, bytes.fromhex(hh) if hh else b"", 0))
            bsum += byte_sum.get(c, 0)

    entries.sort(key=lambda t: (t[1], t[0]))

    h = blake()
    for kind, name, hbytes, sz in entries:
        if kind == 0:
            h.update(b"F\0")
            h.update(name.encode(errors="surrogateescape"))
            h.update(b"\0")
            h.update(hbytes)
            h.update(b"\0")
            h.update(sz.to_bytes(8, "big", signed=True))
        else:
            h.update(b"D\0")
            h.update(name.encode(errors="surrogateescape"))
            h.update(b"\0")
            h.update(hbytes)
    content_digest[d] = h.hexdigest()
    byte_sum[d] = bsum

    # light log
    if args.log_interval and i % 2500 == 0:
        elapsed = time.time() - start
        rate = i / max(1e-6, elapsed)
        eta = int((len(dirs_needed) - i) / max(1e-6, rate))
        print(
            f"[{time.strftime('%F %T')}] dir-content {i}/{len(dirs_needed)} ({i/len(dirs_needed)*100:.1f}%) rate={rate:.1f}/s ETA={eta}s"
        )

# -------------------- Group & report --------------------
print("Stage 4: Analyzing results and generating report...")
true_dupes = []
name_only_but_content_diff = []

for group in candidate_groups:
    # group by content digest
    by_content = defaultdict(list)
    for d in group:
        by_content[content_digest.get(d, "<missing>")].append(d)

    if len(by_content) == 1:
        true_dupes.append(list(by_content.values())[0])
    else:
        # same names, but split into multiple content variants
        name_only_but_content_diff.append(by_content)


# Filter out directories that are contained within other directories in the same duplicate group
def is_contained_in_group(dir_path, group_dirs):
    """Check if a directory is contained within any other directory in the same group"""
    for other_dir in group_dirs:
        if other_dir == dir_path:
            continue
        try:
            dir_path.relative_to(other_dir)
            return True
        except ValueError:
            # dir_path is not contained in other_dir
            continue
    return False


# Filter out contained directories from true_dupes
filtered_true_dupes = []
for g in true_dupes:
    if total_filecount.get(g[0], 0) == 0:
        continue

    # Sort by path depth (shallowest first) to prioritize higher-level directories
    sorted_group = sorted(g, key=lambda p: len(p.parts))

    # Filter out directories that are contained within other directories in the same group
    filtered_group = []
    for d in sorted_group:
        if not is_contained_in_group(d, sorted_group):
            filtered_group.append(d)

    if len(filtered_group) > 1:  # Only keep groups with multiple directories
        filtered_true_dupes.append(filtered_group)

# Filter out contained directories from name_only_but_content_diff
filtered_name_only_dupes = []
for byc in name_only_but_content_diff:
    if total_filecount.get(next(iter(byc))[0], 0) == 0:
        continue

    # Filter each variant in the group
    filtered_byc = {}
    for variant, dirs_list in byc.items():
        # Sort by path depth (shallowest first)
        sorted_dirs = sorted(dirs_list, key=lambda p: len(p.parts))

        # Filter out directories that are contained within other directories in the same variant
        filtered_dirs = []
        for d in sorted_dirs:
            if not is_contained_in_group(d, sorted_dirs):
                filtered_dirs.append(d)

        if len(filtered_dirs) > 1:  # Only keep variants with multiple directories
            filtered_byc[variant] = filtered_dirs

    if filtered_byc:  # Only keep groups that have at least one variant
        filtered_name_only_dupes.append(filtered_byc)

# Output
print(
    f"Analysis complete: Found {len(filtered_true_dupes)} true duplicate groups and {len(filtered_name_only_dupes)} name-only groups"
)
print()

if filtered_true_dupes:
    for g in filtered_true_dupes:
        rep = g[0]
        files_count = total_filecount.get(rep, 0)
        approx_bytes = byte_sum.get(rep, 0)
        print(
            f"=== TRUE DUPLICATE group (names+content match) files={files_count} approx_size={approx_bytes} bytes copies={len(g)} ==="
        )
        for d in sorted(g):
            print(str(d))
        print()

if filtered_name_only_dupes:
    for idx, byc in enumerate(filtered_name_only_dupes, 1):
        # Flatten counts
        total_dirs_in_group = sum(len(v) for v in byc.values())
        any_key = next(iter(byc))
        sample_dir = byc[any_key][0]
        files_count = total_filecount.get(sample_dir, 0)
        print(
            f"=== NAME-DUPLICATE group #{idx} (same filenames/structure) — CONTENT MISMATCH across {len(byc)} variants; dirs={total_dirs_in_group}, files={files_count} ==="
        )
        for variant, dirs_list in sorted(
            byc.items(), key=lambda kv: (-len(kv[1]), kv[0])
        ):
            print(
                f"  -- variant content_digest={variant[:16]}…  copies={len(dirs_list)}"
            )
            for d in sorted(dirs_list):
                print(f"     {d}")
        print()

# Check if we have any non-empty duplicate groups to report
if not filtered_true_dupes and not filtered_name_only_dupes:
    print("No duplicate directories found.")

# Final summary - only count non-empty directories
total_duplicate_dirs = 0
for g in filtered_true_dupes:
    total_duplicate_dirs += len(g)

for byc in filtered_name_only_dupes:
    total_duplicate_dirs += sum(len(v) for v in byc.values())

if total_duplicate_dirs > 0:
    print(
        f"\nSummary: {total_duplicate_dirs} directories are duplicates out of {total_dirs} total directories scanned."
    )
else:
    print(f"\nSummary: No duplicates found among {total_dirs} directories scanned.")
