<#
.SYNOPSIS
  Build Agy.AutoCadBridge and install it as an AutoCAD Autoloader bundle.
  Build Agy.AutoCadBridge và cài thành bundle Autoloader cho AutoCAD.

.DESCRIPTION
  1. dotnet build -c Release (needs .NET 10 SDK + AutoCAD 2027 installed for the acmgd/acdbmgd/accoremgd references).
  2. Creates <OutDir>\Agy.AutoCadBridge.bundle\{PackageContents.xml, Contents\*.dll}.
  3. With -Install, copies the bundle to %ProgramFiles%\Autodesk\ApplicationPlugins (needs admin)
     or, with -PerUser, to %APPDATA%\Autodesk\ApplicationPlugins (AutoCAD may ask to trust it).
     The bridge loads no files at run time and never changes TRUSTEDPATHS; do not add a temp folder there.
     Not %ProgramData%: on AutoCAD 2027 a bundle installed there was not loaded (AcAutoLoader gates that folder).
     Không cài vào %ProgramData%: AutoCAD 2027 không nạp bundle đặt ở đó.
     Warns about copies of the bridge in the other plug-in folders (an old DLL could load instead of the new one).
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
    # ProgramW6432 is the 64-bit Program Files even when this runs in 32-bit PowerShell.
    $programFiles = if ($env:ProgramW6432) { $env:ProgramW6432 } else { $env:ProgramFiles }
    $root = if ($PerUser) { Join-Path $env:APPDATA "Autodesk\ApplicationPlugins" } else { Join-Path $programFiles "Autodesk\ApplicationPlugins" }
    New-Item -ItemType Directory -Path $root -Force | Out-Null
    $target = Join-Path $root "Agy.AutoCadBridge.bundle"
    foreach ($base in @($programFiles, $env:ProgramData, $env:APPDATA)) {
        foreach ($name in @("Agy.AutoCadBridge.bundle", "AgyAutoCadBridge.bundle")) {
            $other = Join-Path $base "Autodesk\ApplicationPlugins\$name"
            if (($other -ne $target) -and (Test-Path $other)) { Write-Warning "Another copy of the bridge exists; remove it or the old DLL may load: $other" }
        }
    }
    if (Test-Path $target) { Remove-Item $target -Recurse -Force }
    Copy-Item $bundle $root -Recurse
    Write-Host "Installed to $target. Start AutoCAD Electrical, then check: [IO.Directory]::GetFiles('\\.\pipe\') | Select-String agy"
}
