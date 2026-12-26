#requires -Version 5.1
<#
  Builds dist\TwistClip-Setup.exe: one file with TwistClip, Python and ffmpeg.

  Needs nothing extra: the C# compiler is part of Windows. Python and ffmpeg are
  taken from this PC, the Python packages come from PyPI.

    -Python <python.exe>   the Python to put in (default: the newest one "py" knows)
    -Ffmpeg <folder>       the folder with ffmpeg.exe and ffprobe.exe
    -Work <folder>         where to build (default: build\setup)
    -KeepParts             use the Python and ffmpeg of the last build again

  Build from a commit that is on main: an installed copy compares itself with main
  and updates to it the first time it starts.
#>
[CmdletBinding()]
param([string]$Python = '', [string]$Ffmpeg = '', [string]$Work = '', [string]$Output = '', [switch]$KeepParts)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $PSScriptRoot
if (-not $Work) { $Work = Join-Path $Root 'build\setup' }
if (-not $Output) { $Output = Join-Path $Root 'dist\TwistClip-Setup.exe' }
if (-not $Ffmpeg) { $Ffmpeg = Join-Path $env:LOCALAPPDATA 'Programs\ffmpeg\bin' }
$utf8 = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem

function Run([string]$Exe, [string[]]$Arguments) {
  $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  $out = & $Exe @Arguments 2>&1 | ForEach-Object { "$_" }
  $code = $LASTEXITCODE; $ErrorActionPreference = $old
  if ($code -ne 0) { $out | Select-Object -Last 25 | Write-Host; throw "$(Split-Path -Leaf $Exe) stopped with code $code" }
  return $out
}

function Clear-Folder([string]$Path) {
  if (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Recurse -Force }
  New-Item -ItemType Directory -Path $Path -Force | Out-Null
}

$parts = Join-Path $Work 'parts\runtime'
$app = Join-Path $Work 'app'
$bin = Join-Path $Work 'bin'
New-Item -ItemType Directory -Path $Work, $bin, (Split-Path -Parent $Output) -Force | Out-Null

# ---- 1. Python and ffmpeg --------------------------------------------------- #
$inPython = Join-Path $parts 'python\python.exe'
if (-not ($KeepParts -and (Test-Path -LiteralPath (Join-Path $parts 'parts.txt')))) {
  Clear-Folder $parts
  if (-not $Python) { $Python = (Run 'py.exe' @('-3', '-c', 'import sys; print(sys.executable)') | Select-Object -First 1) }
  $from = (Run $Python @('-c', 'import sys; print(sys.base_prefix)') | Select-Object -First 1)
  Write-Host "Python from $from"
  $skip = @('Doc', 'include', 'libs', 'Scripts', 'tcl', 'test', 'idlelib', 'tkinter', 'turtledemo', 'site-packages', '__pycache__')
  $null = & robocopy.exe $from (Join-Path $parts 'python') /E /XD $skip /XF NEWS.txt _tkinter.pyd 'tcl*.dll' 'tk*.dll' '_test*.pyd' '_ctypes_test.pyd' '*.pyc' '*.pdb' /NFL /NDL /NJH /NJS /NP
  if ($LASTEXITCODE -ge 8) { throw 'Could not copy Python.' }
  $env:PYTHONNOUSERSITE = '1'
  $site = Join-Path $parts 'python\Lib\site-packages'
  New-Item -ItemType Directory -Path $site -Force | Out-Null
  $null = Run $inPython @('-m', 'ensurepip')
  $needs = Run $inPython @('-c', "import tomllib,sys; print('\n'.join(tomllib.load(open(sys.argv[1],'rb'))['project']['dependencies']))", (Join-Path $Root 'pyproject.toml'))
  Write-Host 'Getting the Python packages'
  $null = Run $inPython (@('-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '--no-warn-script-location', '--only-binary', ':all:') + $needs)
  # These small programs only work in the folder they were made in. TwistClip does not use them.
  Remove-Item -LiteralPath (Join-Path $parts 'python\Scripts') -Recurse -Force -ErrorAction SilentlyContinue
  # Finds TwistClip from any folder: site-packages, Lib, python, runtime, then its own.
  [IO.File]::WriteAllText((Join-Path $site 'twistclip.pth'), "..\..\..\..`n", $utf8)
  $null = Run $inPython @('-m', 'compileall', '-q', '-j', '4', '--invalidation-mode', 'unchecked-hash', (Join-Path $parts 'python\Lib'))

  $ff = Join-Path $parts 'ffmpeg'
  New-Item -ItemType Directory -Path (Join-Path $ff 'bin') -Force | Out-Null
  foreach ($name in 'ffmpeg.exe', 'ffprobe.exe') { Copy-Item -LiteralPath (Join-Path $Ffmpeg $name) -Destination (Join-Path $ff 'bin') }
  Copy-Item -Path (Join-Path $PSScriptRoot 'licences\*.txt') -Destination $ff

  # Which parts these are. Installing again keeps the old ones when this is the same.
  $list = @(Run $inPython @('-VV')) + @(Run $inPython @('-m', 'pip', 'freeze', '--disable-pip-version-check'))
  $list += (Get-FileHash -LiteralPath (Join-Path $ff 'bin\ffmpeg.exe') -Algorithm SHA256).Hash
  [IO.File]::WriteAllText((Join-Path $parts 'parts.txt'), ($list -join "`n"), $utf8)
}

# ---- 2. TwistClip itself, the same files as the share zip -------------------- #
Clear-Folder $app
$zip = Join-Path $Work 'app.zip'
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
$null = Run 'powershell.exe' @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $Root 'scripts\make-share-zip.ps1'), '-Output', $zip, '-NoNetwork')
[IO.Compression.ZipFile]::ExtractToDirectory($zip, $app)
$inner = @(Get-ChildItem -LiteralPath $app -Directory)
if (-not (Test-Path -LiteralPath (Join-Path $app 'pyproject.toml')) -and $inner.Count -eq 1) { $app = $inner[0].FullName }
if (-not (Test-Path -LiteralPath (Join-Path $app 'apps\api\main.py'))) { throw 'The app files are not where they should be.' }
# People open TwistClip.exe, so the files of the zip copy are left out.
foreach ($name in 'HOW-TO-INSTALL-TWISTCLIP.txt', 'Make-Share-Zip.bat', 'Start-TwistClip.bat', '.gitignore') {
  Remove-Item -LiteralPath (Join-Path $app $name) -Force -ErrorAction SilentlyContinue
}
# Written the way GitHub sends it, so the first update does not look like a change of packages.
$project = [IO.File]::ReadAllText((Join-Path $app 'pyproject.toml')).Replace("`r`n", "`n")
[IO.File]::WriteAllText((Join-Path $app 'pyproject.toml'), $project, $utf8)
$ready = (Get-FileHash -LiteralPath (Join-Path $app 'pyproject.toml') -Algorithm SHA256).Hash
[IO.File]::WriteAllText((Join-Path $parts 'python\.twistclip-ready'), $ready, $utf8)

# ---- 3. the two programs ----------------------------------------------------- #
$net = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319'
$version = ([regex]::Match($project, '(?m)^version\s*=\s*"([^"]+)"')).Groups[1].Value
$info = Join-Path $bin 'Info.cs'
[IO.File]::WriteAllText($info, @"
using System.Reflection;
[assembly: AssemblyTitle("TwistClip")]
[assembly: AssemblyProduct("TwistClip")]
[assembly: AssemblyCompany("TwistClip")]
[assembly: AssemblyDescription("Turn long videos into short clips")]
[assembly: AssemblyVersion("$version.0")]
[assembly: AssemblyFileVersion("$version.0")]
"@, $utf8)

function Build-Program([string]$Out, [string[]]$Sources, [string[]]$More = @()) {
  $fonts = Join-Path $Root 'apps\api\static\fonts'
  $a = @('/nologo', '/target:winexe', '/platform:x64', '/optimize+', "/out:$Out", "/lib:$(Join-Path $net 'WPF')",
    '/r:PresentationFramework.dll,PresentationCore.dll,WindowsBase.dll,System.Xaml.dll,System.Windows.Forms.dll,System.IO.Compression.dll',
    "/win32manifest:$(Join-Path $PSScriptRoot 'app.manifest')", "/win32icon:$(Join-Path $PSScriptRoot 'icon.ico')",
    "/res:$(Join-Path $PSScriptRoot 'src\window.xaml'),window.xaml", "/res:$(Join-Path $PSScriptRoot 'icon.ico'),icon.ico")
  foreach ($f in 'jakarta-400', 'jakarta-600', 'jakarta-700', 'sora-700') { $a += "/res:$(Join-Path $fonts "$f.ttf"),$f.ttf" }
  $a += $More + $info
  foreach ($s in $Sources) { $a += Join-Path $PSScriptRoot "src\$s" }
  $null = Run (Join-Path $net 'csc.exe') $a
}

Build-Program (Join-Path $app 'TwistClip.exe') @('Shell.cs', 'Copy.cs', 'Launcher.cs')
# The same program. Its name tells it to remove TwistClip.
Copy-Item -LiteralPath (Join-Path $app 'TwistClip.exe') -Destination (Join-Path $app 'Uninstall.exe')

# ---- 4. one file ------------------------------------------------------------- #
Write-Host 'Packing'
$package = Join-Path $Work 'package.zip'
if (Test-Path -LiteralPath $package) { Remove-Item -LiteralPath $package -Force }
$archive = [IO.Compression.ZipFile]::Open($package, [IO.Compression.ZipArchiveMode]::Create)
try {
  foreach ($base in $app, (Split-Path -Parent $parts)) {
    $cut = $base.TrimEnd('\').Length + 1
    foreach ($f in (Get-ChildItem -LiteralPath $base -Recurse -File -Force)) {
      $name = $f.FullName.Substring($cut).Replace('\', '/')
      $null = [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $f.FullName, $name, [IO.Compression.CompressionLevel]::Optimal)
    }
  }
} finally { $archive.Dispose() }
Build-Program $Output @('Shell.cs', 'Copy.cs', 'Setup.cs') @("/res:$package,package.zip")

$made = Get-Item -LiteralPath $Output
Write-Host ("Made {0} ({1:n0} MB)" -f $made.FullName, ($made.Length / 1MB))
Write-Host ("SHA-256 " + (Get-FileHash -LiteralPath $Output -Algorithm SHA256).Hash.ToLowerInvariant())
