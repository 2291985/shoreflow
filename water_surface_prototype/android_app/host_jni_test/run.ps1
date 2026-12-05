$ErrorActionPreference = 'Stop'
$tools = Join-Path $PSScriptRoot '../../../.work/water-flow-build-tools'
$cmake = (Resolve-Path (Join-Path $tools 'cmake/data/bin/cmake.exe')).Path
$zig = (Resolve-Path (Join-Path $tools 'ziglang/zig.exe')).Path
$ninja = (Resolve-Path (Join-Path $tools 'bin/ninja.exe')).Path
$ar = (Resolve-Path (Join-Path $tools 'zig-ar.cmd')).Path
$ranlib = (Resolve-Path (Join-Path $tools 'zig-ranlib.cmd')).Path
$build = Join-Path $PSScriptRoot '../build/host-jni'
$assets = (Resolve-Path (Join-Path $PSScriptRoot '../app/src/main/assets/golden')).Path
$env:ZIG_LOCAL_CACHE_DIR = Join-Path $build 'zig-local-cache'
$env:ZIG_GLOBAL_CACHE_DIR = Join-Path $build 'zig-global-cache'
& $cmake -S $PSScriptRoot -B $build -G Ninja "-DCMAKE_MAKE_PROGRAM=$ninja" "-DCMAKE_CXX_COMPILER=$zig" "-DCMAKE_CXX_COMPILER_ARG1=c++" "-DHOST_ZIG_AR=$ar" "-DHOST_ZIG_RANLIB=$ranlib" "-DCMAKE_BUILD_TYPE=Release"
if ($LASTEXITCODE) { throw "CMake configuration failed ($LASTEXITCODE)" }
& $cmake --build $build --parallel 4
if ($LASTEXITCODE) { throw "Host compile failed ($LASTEXITCODE)" }
Push-Location $assets
try {
    & (Join-Path $build 'flow_jni_host.exe')
    if ($LASTEXITCODE) { throw "Host JNI replay failed ($LASTEXITCODE)" }
} finally { Pop-Location }
