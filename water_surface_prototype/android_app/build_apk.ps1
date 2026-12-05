[CmdletBinding()]
param([switch]$BootstrapToolchain, [switch]$AlternateGoogleHost)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$workspace = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
if ($workspace -match '[^\x00-\x7F]') {
    # NDK r26 / SDK CMake 3.22.1 can fail before configuration on these paths.
    foreach ($letter in 'ZYXWVUTSRQPONMLKJIHG'.ToCharArray()) {
        $drive = "${letter}:"
        if (Get-PSDrive -Name $letter -ErrorAction SilentlyContinue) { continue }
        & subst.exe $drive $workspace
        if ($LASTEXITCODE -ne 0) { continue }
        try {
            Write-Host "Building through temporary ASCII drive $drive"
            & "$drive\water_surface_prototype\android_app\build_apk.ps1" @PSBoundParameters
        } finally {
            & subst.exe $drive /D
        }
        return
    }
    throw 'No temporary ASCII drive available for the Android NDK build.'
}
$portable = Join-Path $workspace '.work/android-toolchain'
$packages = @('platform-tools', 'platforms;android-34', 'build-tools;34.0.0',
              'ndk;26.3.11579264', 'cmake;3.22.1')
$required = @('platform-tools/adb.exe', 'platforms/android-34/android.jar', 'build-tools/34.0.0/aapt2.exe',
              'ndk/26.3.11579264/source.properties', 'cmake/3.22.1/bin/cmake.exe')
$googleRepo = 'https://dl.google.com/android/repository/'
$googleAlternate = 'https://dl-ssl.google.com/android/repository/'
if ($AlternateGoogleHost) { $googleRepo = $googleAlternate }

function Fetch-Zip($url, $name, $destination, $sha256) {
    $downloads = New-Item -ItemType Directory -Force -Path (Join-Path $portable 'downloads')
    $archive = Join-Path $downloads.FullName $name
    if (!(Test-Path -LiteralPath $archive) -or
        (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ine $sha256) {
        $partial = "$archive.part"
        Write-Host "Downloading $url"
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 120 -Uri $url -OutFile $partial
        if ((Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash -ine $sha256) {
            throw "SHA-256 mismatch: $name"
        }
        Move-Item -LiteralPath $partial -Destination $archive -Force
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $destination -Force
}

function Find-Jdk {
    $homes = @($env:JAVA_HOME, (Join-Path $env:ProgramFiles 'Android/Android Studio/jbr'))
    $javac = Get-Command javac -ErrorAction SilentlyContinue
    if ($javac) { $homes += Split-Path -Parent (Split-Path -Parent $javac.Source) }
    $homes += @(Get-ChildItem -Directory -Path (Join-Path $portable 'jdk') -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty FullName)
    foreach ($homePath in $homes) {
        if ($homePath -and (Test-Path -LiteralPath (Join-Path $homePath 'bin/javac.exe'))) { return $homePath }
    }
}

function Find-Sdk {
    $roots = @($env:ANDROID_HOME, $env:ANDROID_SDK_ROOT, (Join-Path $env:LOCALAPPDATA 'Android/Sdk'),
               (Join-Path $portable 'sdk'))
    foreach ($root in $roots) {
        if ($root -and !($required | Where-Object { !(Test-Path -LiteralPath (Join-Path $root $_)) })) {
            return $root
        }
    }
}

$java = Find-Jdk
$sdk = Find-Sdk
$gradle = Join-Path $portable 'gradle/gradle-8.7/bin/gradle.bat'
$systemGradle = Get-Command gradle -ErrorAction SilentlyContinue

if (!$BootstrapToolchain -and (!$java -or !$sdk -or (!(Test-Path -LiteralPath $gradle) -and !$systemGradle))) {
    $missing = @()
    if (!$java) { $missing += 'JDK 17' }
    if (!$sdk) { $missing += 'SDK 34 + NDK 26.3 + CMake 3.22.1' }
    if (!(Test-Path -LiteralPath $gradle) -and !$systemGradle) { $missing += 'Gradle 8.7' }
    throw "Missing $($missing -join ', '). Re-run with -BootstrapToolchain to download into $portable."
}

if (!$java) {
    $jdkUrl = 'https://aka.ms/download-jdk/microsoft-jdk-17-windows-x64.zip'
    Write-Host "Fetching Microsoft OpenJDK checksum from $jdkUrl.sha256sum.txt"
    $body = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 30 -Uri "$jdkUrl.sha256sum.txt").Content
    if ($body -is [byte[]]) { $body = [Text.Encoding]::ASCII.GetString($body) }
    $sha = [regex]::Match($body, '[0-9a-fA-F]{64}').Value
    if (!$sha) { throw 'Microsoft OpenJDK checksum unavailable.' }
    Fetch-Zip $jdkUrl 'microsoft-jdk-17.zip' (Join-Path $portable 'jdk') $sha
    $java = Find-Jdk
    if (!$java) { throw 'Downloaded JDK 17 did not contain javac.exe.' }
}
$env:JAVA_HOME = $java

if (!$sdk) {
    $sdk = Join-Path $portable 'sdk'
    $manager = Join-Path $sdk 'cmdline-tools/latest/bin/sdkmanager.bat'
    if (!(Test-Path -LiteralPath $manager)) {
        $unpack = Join-Path $portable 'cli-unpacked'
        $checksum = '90ae805d20434428bffcb699c290860f19bb5f66a67e6b330067e3de801fb04a'
        $cli = 'commandlinetools-win-15859902_latest.zip'
        try {
            Fetch-Zip "$googleRepo$cli" 'cmdline-tools.zip' $unpack $checksum
        } catch {
            if ($googleRepo -eq $googleAlternate -or $_.Exception.Message -like 'SHA-256 mismatch*') { throw }
            Write-Warning "Primary Google host failed: $($_.Exception.Message)"
            $googleRepo = $googleAlternate
            Fetch-Zip "$googleRepo$cli" 'cmdline-tools.zip' $unpack $checksum
        }
        New-Item -ItemType Directory -Force -Path (Join-Path $sdk 'cmdline-tools/latest') | Out-Null
        Get-ChildItem -LiteralPath (Join-Path $unpack 'cmdline-tools') | ForEach-Object {
            Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $sdk 'cmdline-tools/latest') -Recurse -Force
        }
    }
    $env:ANDROID_USER_HOME = Join-Path $portable 'android-user'
    $env:ANDROID_HOME = $sdk
    $env:ANDROID_SDK_ROOT = $sdk
    $priorSdkRepo = $env:SDK_TEST_BASE_URL
    try {
        if ($googleRepo -eq $googleAlternate) { $env:SDK_TEST_BASE_URL = $googleAlternate }
        Write-Host "Accepting Android SDK licenses for the portable toolchain via $googleRepo"
        (1..50 | ForEach-Object { 'y' }) | & $manager "--sdk_root=$sdk" --licenses
        if ($LASTEXITCODE -ne 0) { throw "sdkmanager --licenses failed ($LASTEXITCODE)" }
        & $manager "--sdk_root=$sdk" @packages
        if ($LASTEXITCODE -ne 0) { throw "sdkmanager installation failed ($LASTEXITCODE)" }
    } finally {
        $env:SDK_TEST_BASE_URL = $priorSdkRepo
    }
    if (!($sdk = Find-Sdk)) { throw 'Portable SDK installation is incomplete.' }
}
$env:ANDROID_HOME = $sdk
$env:ANDROID_SDK_ROOT = $sdk
$env:ANDROID_USER_HOME = Join-Path $portable 'android-user'
$env:GRADLE_USER_HOME = Join-Path $portable 'gradle-user'

if (!(Test-Path -LiteralPath $gradle)) {
    if ($BootstrapToolchain) {
        $gradleUrl = 'https://downloads.gradle.org/distributions/gradle-8.7-bin.zip'
        $sha = '544c35d6bd849ae8a5ed0bcea39ba677dc40f49df7d1835561582da2009b961d'
        Fetch-Zip $gradleUrl 'gradle-8.7-bin.zip' (Join-Path $portable 'gradle') $sha
    } else {
        $gradle = $systemGradle.Source
    }
}
Push-Location $PSScriptRoot
try {
    $gradleArgs = @('--no-daemon', ':app:syncWebAssets', ':app:assembleDebug')
    if ($googleRepo -eq $googleAlternate) { $gradleArgs += '-PflowvisAlternateGoogleHost=true' }
    & $gradle @gradleArgs
    if ($LASTEXITCODE -ne 0) { throw "Gradle APK build failed ($LASTEXITCODE)" }
    $output = (Resolve-Path 'app/build/outputs/apk/debug/app-debug.apk').Path
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $apk = [IO.Compression.ZipFile]::OpenRead($output)
    try {
        foreach ($entry in @('lib/arm64-v8a/libflow_jni.so', 'assets/web/live.html', 'assets/golden/right/session.json',
            'assets/golden/known_velocity_vfr/session.json')) {
            if ($null -eq $apk.GetEntry($entry)) { throw "APK missing $entry" }
            Write-Host "Verified $entry"
        }
    } finally {
        $apk.Dispose()
    }
    $dist = New-Item -ItemType Directory -Force -Path 'dist'
    $target = Join-Path $dist.FullName 'flowvis-v0.9-arm64-debug.apk'
    Copy-Item -LiteralPath $output -Destination $target -Force
    Get-Item -LiteralPath $target
} finally { Pop-Location }
