#!/bin/bash
set -xe

if [[ "$target_platform" == osx* ]]; then
  # Bazel supplies include paths; clang's default config adds conflicting host headers.
  export CPPFLAGS="$CPPFLAGS --no-default-config"
  # make sure the vendored redis OSX build can find the correct toolchain. the SDKROOT is
  # also passed as we are using at least OSX 10.15 which moves the include directory out
  # of /usr/include to ${SDKROOT}/MacOSX.sdk/usr/include
  if [[ "$target_platform" == osx-arm64 ]]; then
    export LDFLAGS="$LDFLAGS -undefined dynamic_lookup -Wl,-framework,Foundation"
  else
    export LDFLAGS="$LDFLAGS -undefined dynamic_lookup"
  fi
  # https://github.com/conda-forge/bazel-toolchain-feedstock/issues/18
  # delete the line from the template and the CXXFLAGS
  export CXXFLAGS="${CXXFLAGS/-stdlib=libc++ /} -Wno-vla-cxx-extension"
  # Exchange the short exe name for the full path, used in
  #   # bazel_toolchain/cc_wrapper.sh
  sed -i"''" -e'/stdlib=libc/d' $CONDA_PREFIX/share/bazel_toolchain/CROSSTOOL.template
  source gen-bazel-toolchain
  cat >> .bazelrc <<EOF
build --define CONDA_CC=${CC}
build --define CONDA_CFLAGS="${CFLAGS}"
build --define CONDA_AR=${AR}
build --define CONDA_NM=${NM}
build --define CONDA_RANLIB=${RANLIB}
build --define CONDA_SDKROOT=${SDKROOT}
EOF
fi

export LDFLAGS="${LDFLAGS} -lm"
source gen-bazel-toolchain

# Prefer Bazel dependency headers to incompatible copies in the conda prefixes.
python - <<'PYTHON'
import os
from pathlib import Path

for name in ("cc_toolchain_config.bzl", "cc_toolchain_build_config.bzl"):
    path = Path("bazel_toolchain") / name
    text = path.read_text()
    for prefix in (os.environ["PREFIX"], os.environ["BUILD_PREFIX"], os.environ["CONDA_PREFIX"]):
        include = prefix + "/include"
        text = text.replace(f'"-isystem",\n            "{include}"', f'"-idirafter",\n            "{include}"')
        text = text.replace(f"-isystem {include}", f"-idirafter {include}")
    path.write_text(text)
PYTHON

cat >> .bazelrc <<EOF
build --crosstool_top=//bazel_toolchain:toolchain
build --platforms=//bazel_toolchain:target_platform
build --host_platform=//bazel_toolchain:build_platform
build --extra_toolchains=//bazel_toolchain:cc_cf_toolchain
build --extra_toolchains=//bazel_toolchain:cc_cf_host_toolchain
build --logging=6
build --verbose_failures
build --local_resources=cpu=${CPU_COUNT}
EOF

if [[ "${target_platform}" == "osx-arm64" || "${target_platform}" != "${build_platform}" ]]; then
  echo "build --cpu=${TARGET_CPU}" >> .bazelrc
fi

echo '---------------- .bazelrc --------------------------'
cat .bazelrc
echo '----------------------------------------------------'

echo ========================================
echo Fix up the sha in python/ray/_version.py
echo ========================================
python3 ${RECIPE_DIR}/fixup_sha.py python/ray/_version.py ${PKG_VERSION}

cd python/
export SKIP_THIRDPARTY_INSTALL_CONDA_FORGE=1

# https://github.com/prefix-dev/rattler-build/issues/1865
find $CONDA_PREFIX/share/bazel/install | xargs -n 1 touch -mt 203601010101

# now install the thing so conda could pick it up
"${PYTHON}" -m pip install . -vv --no-deps --no-build-isolation

# Ray links its own gRPC, Protobuf and Abseil statically and loads _raylet.so
# with RTLD_GLOBAL. Fail if any of their symbols are exported, since they would
# collide with conda-forge's shared libgrpc behind grpcio (issue #136).
if [[ "$target_platform" == "linux-"* ]]; then
  python3 "${RECIPE_DIR}/check_raylet_symbols.py" "${SP_DIR}/ray/_raylet.so"
else
  # Report only on macOS until the check has been run there.
  python3 "${RECIPE_DIR}/check_raylet_symbols.py" "${SP_DIR}/ray/_raylet.so" || true
fi

bazel clean --expunge
rm -rf "$SRC_DIR/../b-o" "$SRC_DIR/../bazel-root"

if [[ "$target_platform" == "linux-"* ]]; then
  ls -lR $SP_DIR
  # Remove RUNPATH and set RPATH
  for f in "ray/_raylet.so" "ray/core/src/ray/raylet/raylet" "ray/core/src/ray/gcs/gcs_server" "ray/core/libjemalloc.so"; do
    chmod +w $SP_DIR/$f
    patchelf --remove-rpath $SP_DIR/$f
    patchelf --force-rpath --add-rpath $PREFIX/lib $SP_DIR/$f
  done
fi
