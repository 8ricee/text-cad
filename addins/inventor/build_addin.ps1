<#
.SYNOPSIS
  Build Agy.InventorBridge and, with -Install, install it for the current user.

.DESCRIPTION
  1. dotnet build -c Release (needs the .NET 10 SDK and Inventor 2027 for the referenced assemblies).
  2. Creates <OutDir>\Agy.InventorBridge.Inventor.addin and <OutDir>\AgyInventorBridge\*.
  3. With -Install, replaces the add-in in %APPDATA%\Autodesk\Inventor 2027\Addins (no admin rights needed).
     The installed version is first copied to -BackupDir, which is required when there is one.
  Close Inventor before installing: a loaded DLL cannot be overwritten.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File addins\inventor\build_addin.ps1

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File addins\inventor\build_addin.ps1 -Install -BackupDir D:\Backup\inventor-addin
#>
param(
    [string]$OutDir = (Join-Path $PSScriptRoot "dist"),
    [switch]$Install,
    [string]$BackupDir
)

$ErrorActionPreference = "Stop"
$projectDir = Join-Path $PSScriptRoot "Agy.InventorBridge"
$manifestName = "Agy.InventorBridge.Inventor.addin"
$folderName = "AgyInventorBridge"
$addins = Join-Path $env:APPDATA "Autodesk\Inventor 2027\Addins"
$targetManifest = Join-Path $addins $manifestName
$targetFolder = Join-Path $addins $folderName

# Check everything that could stop the installation before building.
if ($Install) {
    if (Get-Process -Name Inventor -ErrorAction SilentlyContinue) { throw "Inventor is running. Close it before installing the add-in." }
    if ((Test-Path $targetManifest) -or (Test-Path $targetFolder)) {
        if (-not $BackupDir) { throw "An installed version exists in $addins. Pass -BackupDir to keep a copy of it." }
        if (Test-Path $BackupDir) { throw "Backup folder already exists: $BackupDir" }
    }
}

dotnet build (Join-Path $projectDir "Agy.InventorBridge.csproj") -c Release -nologo
if ($LASTEXITCODE -ne 0) { throw "dotnet build failed ($LASTEXITCODE)" }

$buildDir = Join-Path $projectDir "bin\Release\net10.0-windows"
if (-not (Test-Path (Join-Path $buildDir "Agy.InventorBridge.dll"))) { throw "Build output not found in $buildDir" }

$outFolder = Join-Path $OutDir $folderName
if (Test-Path $outFolder) { Remove-Item $outFolder -Recurse -Force }
New-Item -ItemType Directory -Path $outFolder -Force | Out-Null
Copy-Item (Join-Path $projectDir $manifestName) $OutDir -Force
# Autodesk and Roslyn assemblies are never shipped (Private=false in the .csproj).
Get-ChildItem $buildDir -File | Where-Object { $_.Extension -in ".dll", ".json", ".pdb" } | Copy-Item -Destination $outFolder
Write-Host "Add-in ready: $OutDir"

if ($Install) {
    if ((Test-Path $targetManifest) -or (Test-Path $targetFolder)) {
        New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null
        if (Test-Path $targetManifest) { Copy-Item $targetManifest $BackupDir }
        if (Test-Path $targetFolder) { Copy-Item $targetFolder $BackupDir -Recurse; Remove-Item $targetFolder -Recurse -Force }
        Write-Host "Previous version copied to $BackupDir"
    }
    New-Item -ItemType Directory -Path $addins -Force | Out-Null
    Copy-Item $outFolder $addins -Recurse
    Copy-Item (Join-Path $OutDir $manifestName) $targetManifest -Force
    Write-Host "Installed to $addins. Start Inventor, then check: [IO.Directory]::GetFiles('\\.\pipe\') | Select-String agy-inventor"
}
