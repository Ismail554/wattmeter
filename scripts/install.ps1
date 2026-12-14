$ErrorActionPreference = "Stop"

[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$Version = if ($env:WATTMETER_VERSION) { $env:WATTMETER_VERSION } else { "latest" }
$InstallDir = if ($env:WATTMETER_INSTALL_DIR) { $env:WATTMETER_INSTALL_DIR } else { Join-Path $env:LOCALAPPDATA "Programs\wattmeter" }
$AssetName = "wattmeter-windows-x86_64.zip"

if ($Version -eq "latest") {
    $Url = "https://github.com/Ismail554/wattmeter/releases/latest/download/$AssetName"
} else {
    $Url = "https://github.com/Ismail554/wattmeter/releases/download/$Version/$AssetName"
}

$TempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("wattmeter-install-" + [guid]::NewGuid().ToString("N"))
$ZipPath = Join-Path $TempDir $AssetName
$ExtractDir = Join-Path $TempDir "extract"

New-Item -ItemType Directory -Path $ExtractDir -Force | Out-Null

try {
    Write-Host "Downloading WattMeter ($Version)..."
    Invoke-WebRequest -Uri $Url -OutFile $ZipPath -UseBasicParsing

    Expand-Archive -Path $ZipPath -DestinationPath $ExtractDir -Force

    $ExistingExe = Join-Path $InstallDir "wattmeter.exe"
    if (Test-Path $ExistingExe) {
        try {
            & $ExistingExe daemon stop 2>$null | Out-Null
        } catch {
        }
        Start-Sleep -Milliseconds 500
    }

    if (Test-Path $InstallDir) {
        Remove-Item -Path $InstallDir -Recurse -Force
    }
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
    Copy-Item -Path (Join-Path $ExtractDir "*") -Destination $InstallDir -Recurse -Force
} finally {
    Remove-Item -Path $TempDir -Recurse -Force -ErrorAction SilentlyContinue
}

$NormalizedInstallDir = $InstallDir.TrimEnd('\')
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
$UserEntries = @()
if ($UserPath) {
    $UserEntries = $UserPath -split ';' | Where-Object { $_ -and $_.Trim() -ne "" }
}

$AlreadyInUserPath = $false
foreach ($Entry in $UserEntries) {
    if ($Entry.Trim().TrimEnd('\').Equals($NormalizedInstallDir, [System.StringComparison]::OrdinalIgnoreCase)) {
        $AlreadyInUserPath = $true
        break
    }
}

if (-not $AlreadyInUserPath) {
    $NewUserPath = ($UserEntries + $InstallDir) -join ';'
    [Environment]::SetEnvironmentVariable("Path", $NewUserPath, "User")
    Write-Host "Added $InstallDir to your User PATH."
}

$SessionEntries = @()
if ($env:Path) {
    $SessionEntries = $env:Path -split ';' | Where-Object { $_ -and $_.Trim() -ne "" }
}
$AlreadyInSessionPath = $false
foreach ($Entry in $SessionEntries) {
    if ($Entry.Trim().TrimEnd('\').Equals($NormalizedInstallDir, [System.StringComparison]::OrdinalIgnoreCase)) {
        $AlreadyInSessionPath = $true
        break
    }
}
if (-not $AlreadyInSessionPath) {
    $env:Path = "$InstallDir;$env:Path"
}

$InstalledVersion = & (Join-Path $InstallDir "wattmeter.exe") --version
Write-Host ""
Write-Host "Installed $InstalledVersion to $InstallDir"
Write-Host "Next steps:"
Write-Host "  wattmeter now"
Write-Host "  wattmeter daemon install"
