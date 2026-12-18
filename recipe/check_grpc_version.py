"""Check Ray's vendored gRPC against the libgrpc selected by conda's pinning."""

import os
from pathlib import Path
import re


dependencies = Path("bazel/ray_deps_setup.bzl").read_text()
vendored = re.search(
    r'name = "com_github_grpc_grpc",.*?'
    r'url = "https://github.com/grpc/grpc/archive/refs/tags/v(\d+)\.(\d+)\.(\d+)\.tar\.gz"',
    dependencies,
    re.DOTALL,
)
if vendored is None:
    raise SystemExit("Cannot find Ray's vendored gRPC version")

prefix = Path(os.environ["PREFIX"])
include = prefix / "Library" / "include" if os.name == "nt" else prefix / "include"
header = (include / "grpcpp" / "version_info.h").read_text()
installed = tuple(
    re.search(rf"#define GRPC_CPP_VERSION_{part}\s+(\d+)", header).group(1)
    for part in ("MAJOR", "MINOR", "PATCH")
)
if vendored.groups()[:2] != installed[:2]:
    raise SystemExit(
        f"Ray vendors gRPC {'.'.join(vendored.groups())}, but conda selects "
        f"libgrpc {'.'.join(installed)}. Update the vendoring patch to match its ABI."
    )
print(f"gRPC ABI matches: vendored {'.'.join(vendored.groups())}, libgrpc {'.'.join(installed)}")
