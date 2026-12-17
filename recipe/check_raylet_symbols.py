#!/usr/bin/env python3
"""Fail if _raylet.so exports gRPC / protobuf / abseil / upb symbols.

`import ray` loads _raylet.so with RTLD_GLOBAL, so every symbol it exports is
visible to libraries loaded after it. conda's grpcio links a *shared*
libgrpc.so that exports the same names, so if Ray's statically linked gRPC
leaks a symbol, calls can bind across the two copies. That was feedstock #136
(Ray Client hang, 2024) and the upb leak fixed by patch 0009 (2026-02).

Ray's linker script (src/ray/ray_version_script.lds; ray_exported_symbols.lds
on macOS) hides them. This verifies that it still does, on the built binary.

Usage: check_raylet_symbols.py <path/to/_raylet.so> [--nm NM] [--from-file nm.txt]

Runs in build-core.sh after `pip install` (NM is set by the conda compiler
activation) and works standalone on a wheel's _raylet.so with nm on PATH.
"""
import argparse
import os
import platform
import re
import subprocess
import sys

# Mangled namespace prefixes we never want exported (Itanium ABI: <len><name>).
FORBIDDEN_NS = r"(4absl|4grpc|9grpc_core|12grpc_event_engine|6google8protobuf|3upb)"
# _Z / __Z (macOS), optional guard/typeinfo/vtable/thunk prefix, optional
# local-scope Z, optional nested-name N and cv-qualifiers, then the namespace.
CXX = re.compile(r"^_?_Z(GV)?(T[IVS]|T[hv][^_]*_)?Z?N?[KVr]*" + FORBIDDEN_NS)
# C symbols from gRPC core, gpr, upb, census.
C = re.compile(r"^_?(grpc_|gpr_|upb_|_upb_|census_)")
# Instantiations over Ray's own types (grpc::ClientAsyncResponseReader<ray::rpc::X>,
# absl::flat_hash_map<ray::...>) are Ray code and the version script exports
# them on purpose (*3ray*rpc* etc). `3ray` is the mangled `ray` namespace.
RAY = re.compile(r"3ray")
# Exact mangled names that are known-harmless; keep empty unless proven needed.
ALLOW = set()


def exported_symbols(path, nm):
    if platform.system() == "Darwin":
        cmd = [nm, "-gU", path]  # external, defined only
    else:
        # --extern-only: .dynsym can also list LOCAL symbols (thread-local
        # variables of the static gRPC, for one). Nothing can bind to those.
        cmd = [nm, "-D", "--defined-only", "--extern-only", path]
    out = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
    return parse(out)


def parse(nm_output):
    names = []
    for line in nm_output.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        names.append(parts[-1])
    return names


def offenders(names):
    bad = []
    for n in names:
        if n in ALLOW:
            continue
        if C.match(n) or (CXX.match(n) and not RAY.search(n)):
            bad.append(n)
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("so", nargs="?", help="path to _raylet.so")
    ap.add_argument("--nm", default=os.environ.get("NM", "nm"))
    ap.add_argument("--from-file", help="parse saved nm output instead of running nm")
    ap.add_argument("--max-print", type=int, default=40)
    a = ap.parse_args()

    if a.from_file:
        names = parse(open(a.from_file).read())
    elif a.so:
        names = exported_symbols(a.so, a.nm)
    else:
        ap.error("need a .so path or --from-file")

    bad = offenders(names)
    print(f"{len(names)} exported symbols, {len(bad)} from gRPC/protobuf/abseil/upb "
          f"not instantiated over ray:: types")
    if bad:
        for n in bad[: a.max_print]:
            print("  " + n)
        if len(bad) > a.max_print:
            print(f"  ... {len(bad) - a.max_print} more")
        sys.exit(
            "_raylet.so exports third-party gRPC/protobuf/abseil/upb symbols. "
            "They collide with conda's shared libgrpc in the same process "
            "(feedstock #136). Fix src/ray/ray_version_script.lds "
            "(ray_exported_symbols.lds on macOS) in Ray, or add a feedstock patch."
        )
    print("symbol check OK")


if __name__ == "__main__":
    main()
