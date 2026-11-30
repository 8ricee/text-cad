<#
.SYNOPSIS
  Build Agy.AutoCadBridge and install it as an AutoCAD Autoloader bundle.
  Build Agy.AutoCadBridge và cài thành bundle Autoloader cho AutoCAD.

.DESCRIPTION
  1. dotnet build -c Release (needs .NET 10 SDK + AutoCAD 2027 installed for the acmgd/acdbmgd/accoremgd references).
  2. Creates <OutDir>\Agy.AutoCadBridge.bundle\{PackageContents.xml, Contents\*.dll}.
  3. With -Install, copies the bundle to %ProgramData%\Autodesk\ApplicationPlugins (trusted location, needs admin)
     or, with -PerUser, to %APPDATA%\Autodesk\ApplicationPlugins (AutoCAD may ask to trust it; add to TRUSTEDPATHS).
  Close AutoCAD before installing: a loaded DLL cannot be overwritten.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File addins\autocad\build_bundle.ps1 -Install
#>
param(
    [string]$OutDir = (Join-Path $PSScriptRoot "dist"),
    [switch]$Install,
    [switch]$PerUser
)

$ErrorActionPreference = "Stop"
$project = Join-Path $PSScriptRoot "Agy.AutoCadBridge\Agy.AutoCadBridge.csproj"
$bundle = Join-Path $OutDir "Agy.AutoCadBridge.bundle"
$contents = Join-Path $bundle "Contents"

if (Get-Process -Name acad -ErrorAction SilentlyContinue) {
    if ($Install) { throw "AutoCAD (acad.exe) is running. Close it before installing the bundle." }
}

dotnet build $project -c Release -nologo
if ($LASTEXITCODE -ne 0) { throw "dotnet build failed ($LASTEXITCODE)" }

$buildDir = Join-Path $PSScriptRoot "Agy.AutoCadBridge\bin\Release\net10.0-windows"
if (-not (Test-Path (Join-Path $buildDir "Agy.AutoCadBridge.dll"))) { throw "Build output not found in $buildDir" }

if (Test-Path $bundle) { Remove-Item $bundle -Recurse -Force }
New-Item -ItemType Directory -Path $contents -Force | Out-Null
Copy-Item (Join-Path $PSScriptRoot "Agy.AutoCadBridge\PackageContents.xml") $bundle
# Autodesk assemblies are never shipped (Private=false in the .csproj); copy only our DLL + its own dependencies.
Get-ChildItem $buildDir -File | Where-Object { $_.Extension -in ".dll", ".json", ".pdb" } | Copy-Item -Destination $contents
Write-Host "Bundle ready: $bundle"

if ($Install) {
    $root = if ($PerUser) { Join-Path $env:APPDATA "Autodesk\ApplicationPlugins" } else { Join-Path $env:ProgramData "Autodesk\ApplicationPlugins" }
    New-Item -ItemType Directory -Path $root -Force | Out-Null
    $target = Join-Path $root "Agy.AutoCadBridge.bundle"
    if (Test-Path $target) { Remove-Item $target -Recurse -Force }
    Copy-Item $bundle $root -Recurse
    Write-Host "Installed to $target. Start AutoCAD Electrical, then check: [IO.Directory]::GetFiles('\\.\pipe\') | Select-String agy"
}
