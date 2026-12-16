#!/usr/bin/env python3
"""Compare the two traversal paths on deterministic small, diverse fixtures."""
import os
import random
from pathlib import Path
import subprocess
import sys
import tempfile

binary = str(Path(sys.argv[1]).resolve(strict=True))
base_env = {**os.environ, "LC_ALL": "C"}
base_env.pop("FD_RESEARCH_SERIAL", None)
serial_env = {**base_env, "FD_RESEARCH_SERIAL": "1"}

def invoke(root, args, env):
    return subprocess.run([binary, "--threads", "1", "--color", "never",
                           "--print0", *args], cwd=root, env=env,
                          capture_output=True, timeout=10)

with tempfile.TemporaryDirectory(prefix="fd-parity-") as tmp:
    root = Path(tmp)
    for name in ("sub", "sub/nested", "other", ".hidden-dir", "ignored"):
        (root / name).mkdir()
    for name in ("a.txt", "a.bin", ".hidden", "sub/a.txt", "sub/b.rs",
                 "sub/nested/c.txt", "other/D.TXT", ".hidden-dir/e.txt",
                 "ignored/skip.txt", "sub/space name.txt"):
        (root / name).write_bytes(b"test")
    (root / ".fdignore").write_text("ignored/\n")
    (root / ".ignore").write_text("*.bin\n")
    # Windows runners may not grant symlink creation privileges.
    symlinks = True
    try:
        (root / "link").symlink_to("sub", target_is_directory=True)
        (root / "broken").symlink_to("missing")
    except OSError as exc:
        if os.name != "nt":
            raise
        symlinks = False
        print("Symlink-specific coverage unavailable:", exc)
    (root / "sub" / ".ignore").write_text("*.rs\n")
    (root / "unicode-é.txt").write_bytes(b"test")
    (root / "sub" / "empty").mkdir()
    rng = random.Random(2072)
    for i in range(24):
        d = root / "generated" / f"dir{i:02d}"
        d.mkdir(parents=True)
        for j in range(rng.randrange(1, 8)):
            (d / f"entry{j:02d}.{rng.choice(('txt', 'bin', 'rs'))}").write_bytes(
                b"x" * rng.randrange(1, 128))
    (root / "generated" / ".fdignore").write_text("dir03/\n*.bin\n")
    options = [
        ["."], ["--hidden", "."], ["--no-ignore", "."],
        ["--hidden", "--no-ignore", "."], ["--type", "f", "."],
        ["--type", "d", "."], ["--type", "l", "."],
        ["--extension", "txt", "."], ["--glob", "*.txt"],
        ["--full-path", "nested"], ["--max-depth", "1", "."],
        ["--min-depth", "2", "."], ["--exclude", "other", "."],
        ["--size", "+1b", "."], ["--follow", "."],
        ["--absolute-path", "."], [".", "sub", "other"],
        ["--quiet", "a.txt"], ["--quiet", "no-such-match"],
        ["--prune", "sub"], ["--ignore-contain", ".ignore", "."],
    ]
    options += [
        ["--case-sensitive", "D.TXT"], ["--ignore-case", "D.TXT"],
        ["--fixed-strings", "space name"], ["--glob", "**/*.txt"],
        ["--type", "empty", "."], ["--max-results", "1", "^unicode-é"],
        ["--size", "-64b", "."], ["--max-depth", "3", "entry"],
        ["--min-depth", "3", "entry"], ["--exclude", "*.rs", "entry"],
        ["--hidden", "--no-ignore", "--type", "f", "entry"],
        ["--no-ignore", "--extension", "bin", "."],
        ["--extension", "rs", "."], ["--type", "d", "generated"],
        ["--full-path", "dir0[1-5]"], ["--quiet", "unicode-é"],
        ["--glob", "unicode-*"], ["--prune", "dir0[1-5]"],
    ]
    if not symlinks:
        options = [a for a in options if a != ["--type", "l", "."] and "--follow" not in a]
    # Do not assume order parity: the public search may stream results in
    # discovery order. Limit checks use unique matches.
    for args in options:
        a, b = invoke(root, args, base_env), invoke(root, args, serial_env)
        # Compare results with multiplicity, status and diagnostics.
        assert (a.returncode, sorted(a.stdout.split(b"\0")), a.stderr) == (
            b.returncode, sorted(b.stdout.split(b"\0")), b.stderr
        ), (args, a, b)
        print("PASS", args, "exit", a.returncode)
    print(f"Parity checks passed: {len(options)}")
