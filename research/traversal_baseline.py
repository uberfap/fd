#!/usr/bin/env python3
"""Fork-only warm-cache traversal benchmark with output parity checks."""
import argparse
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import tempfile
import time


def output_paths(command, cwd):
    output = subprocess.run(command, cwd=cwd, check=True, capture_output=True,
                            timeout=30).stdout
    return [os.fsdecode(p.removeprefix(b"./")) for p in output.split(b"\0") if p]


def timed(command, cwd):
    start = time.perf_counter()
    subprocess.run(command, cwd=cwd, stdout=subprocess.DEVNULL,
                   stderr=subprocess.PIPE, check=True, timeout=30)
    return time.perf_counter() - start


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fd", required=True, type=Path)
    parser.add_argument("--rg", required=True, type=Path)
    parser.add_argument("--output", default=Path("traversal-report.json"), type=Path)
    args = parser.parse_args()
    fd, rg = (str(p.resolve(strict=True)) for p in (args.fd, args.rg))
    report = {"platform": platform.platform(), "cpus": os.cpu_count(),
              "versions": {p: subprocess.check_output([p, "--version"], text=True).strip()
                           for p in (fd, rg)}, "cases": []}
    rng = random.Random(2072)
    with tempfile.TemporaryDirectory(prefix="fd-benchmark-") as root:
        for layout, dirs, files in [("wide", 200, 500), ("sparse", 5000, 3)]:
            cwd = Path(root) / layout
            cwd.mkdir()
            expected = set()
            for i in range(dirs):
                directory = cwd / f"group{i // 20:04d}" / f"dir{i:04d}"
                directory.mkdir(parents=True)
                for j in range(files):
                    name = f"file{j:04d}.txt"
                    if j == 0:
                        name = ".hidden"
                    path = directory / name
                    path.touch()
                    expected.add(path.relative_to(cwd).as_posix())
            for threads in (1, 4, None):
                commands = {
                    "fd": [fd, "--hidden", "--no-ignore", "--type", "f",
                           "--color", "never", "--print0"],
                    "rg": [rg, "--files", "--hidden", "--no-ignore",
                           "--color", "never", "--null"],
                }
                if threads is not None:
                    for command in commands.values():
                        command += ["--threads", str(threads)]
                commands["fd"].append(".")
                if threads == 1:
                    commands["fd_serial"] = ["env", "FD_RESEARCH_SERIAL=1", *commands["fd"]]
                # A no-type regex that matches only the generated leaf filenames
                # separates the cost of type filtering from regex matching.
                commands["fd_regex"] = [
                    value for i, value in enumerate(commands["fd"])
                    if value != "--type" and not (i > 0 and commands["fd"][i - 1] == "--type")
                ]
                commands["fd_regex"][-1] = r"^(file[0-9]+\.txt|\.hidden)$"
                commands["fd_regex_type"] = commands["fd"][:-1] + [commands["fd_regex"][-1]]
                for name, command in commands.items():
                    paths = output_paths(command, cwd)
                    if len(paths) != len(expected) or set(paths) != expected:
                        raise RuntimeError(f"{name}: output mismatch for {layout}: "
                                           f"missing={len(expected-set(paths))}, "
                                           f"extra={len(set(paths)-expected)}, "
                                           f"duplicate={len(paths)-len(set(paths))}")
                timings = {name: [] for name in commands}
                for _ in range(3):
                    for command in commands.values():
                        timed(command, cwd)
                for _ in range(12):
                    order = list(commands)
                    rng.shuffle(order)
                    for name in order:
                        timings[name].append(timed(commands[name], cwd))
                report["cases"].append({
                    "layout": layout, "files": len(expected), "threads": threads,
                    "commands": commands, "samples_seconds": timings,
                    "median_seconds": {k: statistics.median(v) for k, v in timings.items()},
                    "output_parity": True,
                })
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
