param(
    [string]$Python = "",
    [string]$OutputRoot = "",
    [switch]$WithCudaComponent,
    [switch]$SkipFrozenSelfCheck
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = (Resolve-Path (Join-Path $ScriptDir "..")).Path
$SpecPath = Join-Path $ScriptDir "FilmFoundry.spec"

if ([string]::IsNullOrWhiteSpace($Python)) {
    $Python = (Get-Command python -ErrorAction Stop).Source
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python executable not found: $Python"
}

$QtVersion = ([string](& $Python -c "from PySide6 import QtCore; print(QtCore.qVersion())")).Trim()
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($QtVersion)) {
    throw "The selected Python environment does not have a usable PySide6 runtime."
}

& $Python -c "import PyInstaller" *> $null
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller is not installed in $Python. Install PyInstaller in the selected build environment first."
}

Push-Location $ProjectRoot
$OriginalPath = $env:PATH
$OriginalCudaBuild = $env:FILM_FOUNDRY_BUILD_CUDA_COMPONENT
try {
    # PyInstaller also resolves native dependencies through PATH. Restrict it to
    # this Python/Conda environment and Windows, not unrelated caller tools.
    $PythonRoot = Split-Path -Parent $Python
    $WindowsRoot = [Environment]::GetFolderPath('Windows')
    $env:PATH = (@(
        $PythonRoot,
        (Join-Path $PythonRoot 'Library\bin'),
        (Join-Path $PythonRoot 'DLLs'),
        (Join-Path $PythonRoot 'Scripts'),
        (Join-Path $WindowsRoot 'System32'),
        $WindowsRoot
    ) | Where-Object { Test-Path -LiteralPath $_ -PathType Container }) -join ';'
    if ([string]::IsNullOrWhiteSpace($OutputRoot)) {
        $OutputRoot = Join-Path $ProjectRoot "portable_build"
    }
    $OutputRoot = [System.IO.Path]::GetFullPath($OutputRoot)
    $ImageOutputRoot = [System.IO.Path]::GetFullPath((Join-Path $ProjectRoot "outputs"))
    if ($OutputRoot.Equals($ImageOutputRoot, [System.StringComparison]::OrdinalIgnoreCase) -or
        $OutputRoot.StartsWith($ImageOutputRoot + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "outputs is reserved for processed images. Choose a dedicated build directory."
    }
    $PortableRoot = Join-Path $OutputRoot "FilmFoundry"
    $ComponentPackage = Join-Path $OutputRoot "CUDA-Addon"
    $ComponentRoot = Join-Path $ComponentPackage "FilmFoundry-CUDA"
    if (Test-Path -LiteralPath $PortableRoot) {
        throw "Build destination already exists: $PortableRoot. Choose a fresh -OutputRoot; existing applications and user data are never overwritten."
    }
    if ($WithCudaComponent) {
        if (Test-Path -LiteralPath $ComponentPackage) { throw "Component destination already exists: $ComponentPackage" }
        & $Python -c "from importlib.metadata import version; [version(p) for p in ('cupy-cuda12x','cuda-pathfinder','nvidia-cuda-runtime-cu12','nvidia-cuda-nvrtc-cu12')]"
        if ($LASTEXITCODE -ne 0) { throw 'Install the project cuda extra in the build environment to create the optional component.' }
    }
    $env:FILM_FOUNDRY_BUILD_CUDA_COMPONENT = if ($WithCudaComponent) { '1' } else { '0' }
    $BuildOptions = @("--distpath", $OutputRoot, "--workpath", (Join-Path $OutputRoot ".build"))
    & $Python -m PyInstaller --noconfirm --clean @BuildOptions $SpecPath
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed with exit code $LASTEXITCODE."
    }

    $GuiExecutable = Join-Path $PortableRoot "FilmFoundry.exe"
    $ConsoleExecutable = Join-Path $PortableRoot "FilmFoundryCLI.exe"
    foreach ($Executable in @($GuiExecutable, $ConsoleExecutable)) {
        if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) {
            throw "Build completed without $Executable."
        }
    }

    $BundledQtPlatform = Get-ChildItem `
        -LiteralPath (Join-Path $PortableRoot "_internal") `
        -Recurse `
        -Filter "qwindows.dll" `
        -File | Select-Object -First 1
    if ($null -eq $BundledQtPlatform) {
        throw "Portable package is missing the PySide6 qwindows platform plugin."
    }

    @(
        "input_images",
        "outputs",
        "outputs\negatives",
        "outputs\positives",
        "user_presets",
        "user_presets\film",
        "user_presets\develop",
        "languages",
        "user_presets\scanner"
    ) | ForEach-Object {
        New-Item -ItemType Directory -Force -Path (Join-Path $PortableRoot $_) | Out-Null
    }

    Copy-Item -LiteralPath (Join-Path $ScriptDir "PORTABLE_README.txt") -Destination (Join-Path $PortableRoot "README.txt") -Force
    # Collect notices without changing the runtime; this also repairs existing packages.
    & (Join-Path $ScriptDir "collect_windows_licenses.ps1") -PortableRoot $PortableRoot -Python $Python
    $NativeNotices = Join-Path $PortableRoot 'licenses/windows-native'
    & $Python (Join-Path $ScriptDir 'collect_native_notices.py') --toc (Join-Path $OutputRoot '.build/FilmFoundry/Analysis-00.toc') --python-root $PythonRoot --output $NativeNotices
    if ($LASTEXITCODE -ne 0) { throw 'Native dependency provenance check failed.' }
    if ($WithCudaComponent) {
        & $Python (Join-Path $ScriptDir 'collect_native_notices.py') --toc (Join-Path $OutputRoot '.build/FilmFoundry/cuda-native.toc') --python-root $PythonRoot --output (Join-Path $ComponentRoot 'licenses/windows-native') --cuda-component
        if ($LASTEXITCODE -ne 0) { throw 'CUDA native dependency provenance check failed.' }
        Copy-Item -LiteralPath (Join-Path $ScriptDir 'CUDA_README.txt') -Destination (Join-Path $ComponentPackage 'README.txt')
        Copy-Item -LiteralPath (Join-Path $ProjectRoot 'COPYING') -Destination $ComponentRoot
    }
    & $Python (Join-Path $ScriptDir 'prepare_source_release.py') $PortableRoot --portable-docs
    if ($LASTEXITCODE -ne 0) { throw 'Portable guide or language pack copy failed.' }
    foreach ($Notice in @('LICENSE','COPYING')) {
        Copy-Item -LiteralPath (Join-Path $ProjectRoot $Notice) -Destination $PortableRoot
    }

    if (-not $SkipFrozenSelfCheck) {
        $SelfCheck = Start-Process `
            -FilePath $GuiExecutable `
            -ArgumentList "--self-check" `
            -WindowStyle Hidden `
            -Wait `
            -PassThru
        if ($SelfCheck.ExitCode -ne 0) {
            throw "Frozen runtime self-check failed with exit code $($SelfCheck.ExitCode). See self-check-error.log."
        }
        $ApiJson = & $ConsoleExecutable api info
        if ($LASTEXITCODE -ne 0) {
            throw "Frozen console API failed with exit code $LASTEXITCODE."
        }
        $ApiInfo = $ApiJson | Out-String | ConvertFrom-Json
        if (-not $ApiInfo.ok -or $ApiInfo.api_version -ne 1 -or $ApiInfo.commands -notcontains 'full') {
            throw "Frozen console API returned invalid capability information."
        }
        $SessionJson = '{"api_version":1,"request_id":"frozen-check","command":"info"}' | & $ConsoleExecutable api serve
        if ($LASTEXITCODE -ne 0) {
            throw "Frozen API session failed with exit code $LASTEXITCODE."
        }
        $SessionInfo = $SessionJson | Out-String | ConvertFrom-Json
        if (-not $SessionInfo.ok -or $SessionInfo.request_id -ne 'frozen-check' -or
            $SessionInfo.result.session.protocol -ne 'jsonl') {
            throw "Frozen console API session returned invalid capability information."
        }
    }
    else {
        Write-Warning "Frozen self-checks skipped; check FilmFoundry.exe and FilmFoundryCLI.exe before release."
    }

    Write-Host "Portable build ready: $PortableRoot (Qt $QtVersion)"
    if ($WithCudaComponent) { Write-Host "Optional CUDA package ready: $ComponentPackage" }
}
finally {
    $env:PATH = $OriginalPath
    $env:FILM_FOUNDRY_BUILD_CUDA_COMPONENT = $OriginalCudaBuild
    Pop-Location
}
