#!/usr/bin/env python3
"""Compare the two traversal paths on deterministic small, diverse fixtures."""
import os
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
    (root / "link").symlink_to("sub", target_is_directory=True)
    (root / "broken").symlink_to("missing")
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
    for args in options:
        a, b = invoke(root, args, base_env), invoke(root, args, serial_env)
        # Compare sets with multiplicity, not traversal order. Small searches
        # are also expected to preserve ordering when both are buffered.
        assert (a.returncode, sorted(a.stdout.split(b"\0")), a.stderr) == (
            b.returncode, sorted(b.stdout.split(b"\0")), b.stderr
        ), (args, a, b)
        print("PASS", args, "exit", a.returncode)
    print(f"Parity checks passed: {len(options)}")
