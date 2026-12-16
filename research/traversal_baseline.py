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


def output_paths(command, cwd, env):
    output = subprocess.run(command, cwd=cwd, check=True, capture_output=True,
                            timeout=30, env=env).stdout
    return [Path(os.fsdecode(p)).as_posix().removeprefix("./")
            for p in output.split(b"\0") if p]


def timed(command, cwd, env):
    start = time.perf_counter()
    subprocess.run(command, cwd=cwd, stdout=subprocess.DEVNULL,
                   stderr=subprocess.PIPE, check=True, timeout=30, env=env)
    return time.perf_counter() - start


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fd", required=True, type=Path)
    parser.add_argument("--rg", type=Path, help="Optional ripgrep reference executable")
    parser.add_argument("--single-thread-only", action="store_true")
    parser.add_argument("--probe", type=Path, help="Optional isolated walker executable")
    parser.add_argument("--output", default=Path("traversal-report.json"), type=Path)
    args = parser.parse_args()
    fd = str(args.fd.resolve(strict=True))
    rg = str(args.rg.resolve(strict=True)) if args.rg else None
    probe = str(args.probe.resolve(strict=True)) if args.probe else None
    base_env = {k: v for k, v in os.environ.items() if k != "FD_RESEARCH_SERIAL"}
    report = {"platform": platform.platform(), "cpus": os.cpu_count(),
              "versions": {p: subprocess.check_output([p, "--version"], text=True).strip()
                           for p in (fd, rg) if p is not None}, "cases": []}
    rng = random.Random(2072)
    with tempfile.TemporaryDirectory(prefix="fd-benchmark-") as root:
        for layout, dirs, files, thread_counts in [
            ("wide", 200, 500, (1, 4, None)),
            ("sparse", 5000, 3, (1, 4, None)),
            ("equal_dense", 60, 500, (1,)),
            ("equal_medium", 600, 50, (1,)),
            ("equal_sparse", 10000, 3, (1,)),
        ]:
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
            isolated = None
            if probe:
                result = subprocess.run([probe, str(cwd)], check=True, capture_output=True,
                                        text=True, timeout=120, env=base_env)
                isolated = {"raw_output": result.stdout}
                for line in result.stdout.splitlines():
                    key, sep, value = line.partition("=")
                    if sep and key in ("serial_median_ms", "parallel_median_ms"):
                        isolated[key] = float(value)
                if not all(k in isolated for k in ("serial_median_ms", "parallel_median_ms")):
                    raise RuntimeError(f"missing isolated walker timings for {layout}")
            for threads in ((1,) if args.single_thread_only else thread_counts):
                commands = {
                    "fd": [fd, "--hidden", "--no-ignore", "--type", "f",
                           "--color", "never", "--print0"],
                }
                if rg:
                    commands["rg"] = [rg, "--files", "--hidden", "--no-ignore",
                                      "--color", "never", "--null"]
                if threads is not None:
                    for command in commands.values():
                        command += ["--threads", str(threads)]
                commands["fd"].append(".")
                if threads == 1:
                    commands["fd_serial"] = commands["fd"].copy()
                # A no-type regex that matches only the generated leaf filenames
                # separates the cost of type filtering from regex matching.
                commands["fd_regex"] = [
                    value for i, value in enumerate(commands["fd"])
                    if value != "--type" and not (i > 0 and commands["fd"][i - 1] == "--type")
                ]
                commands["fd_regex"][-1] = r"^(file[0-9]+\.txt|\.hidden)$"
                commands["fd_regex_type"] = commands["fd"][:-1] + [commands["fd_regex"][-1]]
                environments = {
                    name: {**base_env, "FD_RESEARCH_SERIAL": "1"} if name == "fd_serial"
                    else base_env for name in commands
                }
                for name, command in commands.items():
                    paths = output_paths(command, cwd, environments[name])
                    if len(paths) != len(expected) or set(paths) != expected:
                        raise RuntimeError(f"{name}: output mismatch for {layout}: "
                                           f"missing={len(expected-set(paths))}, "
                                           f"extra={len(set(paths)-expected)}, "
                                           f"duplicate={len(paths)-len(set(paths))}")
                timings = {name: [] for name in commands}
                for _ in range(3):
                    for name, command in commands.items():
                        timed(command, cwd, environments[name])
                for _ in range(12):
                    order = list(commands)
                    rng.shuffle(order)
                    for name in order:
                        timings[name].append(timed(commands[name], cwd, environments[name]))
                paired = None
                if "fd_serial" in timings:
                    ratios = [serial / parallel for serial, parallel in
                              zip(timings["fd_serial"], timings["fd"])]
                    paired = {"serial_over_parallel": ratios,
                              "median_ratio": statistics.median(ratios),
                              "serial_wins": sum(r < 1 for r in ratios)}
                report["cases"].append({
                    "layout": layout, "files": len(expected), "leaf_dirs": dirs,
                    "files_per_leaf": files, "threads": threads,
                    "isolated_walker": isolated, "paired_serial_comparison": paired,
                    "environment_overrides": {"fd_serial": {"FD_RESEARCH_SERIAL": "1"}}
                    if "fd_serial" in commands else {},
                    "commands": commands, "samples_seconds": timings,
                    "median_seconds": {k: statistics.median(v) for k, v in timings.items()},
                    "output_parity": True,
                })
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
