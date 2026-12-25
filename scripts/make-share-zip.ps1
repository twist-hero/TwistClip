#requires -Version 5.1
<#
  Builds a clean zip of TwistClip that can be sent to friends.

  The zip leaves out .git, .venv, user data, logs, tests and developer docs.
  It includes Start-TwistClip.bat, so a friend just unzips it and double-clicks
  Start-TwistClip.bat.

  It also writes a .twistclip-version stamp (the current git commit) inside the
  zip, so a friend's copy knows whether it is already up to date when it checks
  GitHub for updates.

  Optional arguments:
    -Output <path>   where to write the zip (default: dist\TwistClip-share-<date>.zip)
    -IncludeTests    include the tests folder in the zip
    -NoNetwork       don't check GitHub to see whether the repo is public
#>
[CmdletBinding()]
param(
  [string]$Output = '',
  [switch]$IncludeTests,
  [switch]$NoNetwork
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root
Add-Type -AssemblyName System.IO.Compression.FileSystem

# Look: the same pro style as scripts/start.ps1 (keep the two in step). It needs
# a real console window with colour support that is wide enough. Everything else
# (piped output, old consoles, NO_COLOR) gets plain text. This file stays ASCII,
# so special characters are built from their codes.
$script:UiPro = $false
try {
  $script:UiPro = (-not [Console]::IsOutputRedirected) -and
    [bool]$Host.UI.SupportsVirtualTerminal -and
    (-not $env:NO_COLOR) -and
    ([int][Console]::WindowWidth -ge 76)
} catch { $script:UiPro = $false }

$script:UiEsc = [string][char]27
$script:UiBusyLen = 0
$script:UiRgb = @{
  Cyan     = '167;164;255'
  DarkCyan = '92;88;190'
  Green    = '74;222;128'
  Yellow   = '255;201;77'
  Red      = '255;107;94'
  White    = '245;245;247'
  Gray     = '184;185;194'
  DarkGray = '124;126;141'
}
$script:UiGlyph = @{
  H = [string][char]0x2500; V = [string][char]0x2502
  TL = [string][char]0x250C; TR = [string][char]0x2510; BL = [string][char]0x2514; BR = [string][char]0x2518
  Todo = [string][char]0x00B7
}

function Write-Ui([string]$Text, [string]$Color = '', [switch]$NoNewline) {
  if ($script:UiPro -and $Color -and $script:UiRgb.ContainsKey($Color)) {
    Write-Host ($script:UiEsc + '[38;2;' + $script:UiRgb[$Color] + 'm' + $Text + $script:UiEsc + '[0m') -NoNewline:$NoNewline
  } elseif ($Color) {
    Write-Host $Text -ForegroundColor $Color -NoNewline:$NoNewline
  } else {
    Write-Host $Text -NoNewline:$NoNewline
  }
}

# A short "working on it" line that disappears when the next message is written.
function Show-Busy([string]$Text) {
  if (-not $script:UiPro) { return }
  Clear-Busy
  $line = '   ' + $script:UiGlyph.Todo + ' ' + $Text + '...'
  Write-Ui $line 'DarkGray' -NoNewline
  $script:UiBusyLen = $line.Length
}

function Clear-Busy {
  if ($script:UiBusyLen -gt 0) {
    Write-Host ("`r" + (' ' * $script:UiBusyLen) + "`r") -NoNewline
    $script:UiBusyLen = 0
  }
}

function Say([string]$Text, [string]$Color = 'Gray') { Clear-Busy; Write-Ui $Text $Color }

# One finished step. Plain output only shows the result at the end.
function Done([string]$Text) {
  if (-not $script:UiPro) { return }
  Clear-Busy
  Write-Ui ('   ' + [string][char]0x221A + '  ') 'Green' -NoNewline
  Write-Ui $Text 'White'
}

# A row inside the result box.
function Write-CardRow([string]$Label, [string]$Value, [string]$Color = 'White') {
  if ($Value.Length -gt 53) { $Value = $Value.Substring(0, 17) + '...' + $Value.Substring($Value.Length - 33) }
  Write-Ui ('  ' + $script:UiGlyph.V) 'DarkCyan' -NoNewline
  Write-Ui ('  {0,-11}' -f $Label) 'DarkGray' -NoNewline
  Write-Ui $Value.PadRight(55) $Color -NoNewline
  Write-Ui $script:UiGlyph.V 'DarkCyan'
}

# Big block logo. The rows use stand-ins (7 J L F = |) for the double line characters.
function Write-ProLogo {
  $rows = @(
    '########7##7    ##7##7#######7########7 ######7##7     ##7######7 ',
    'L==##F==J##|    ##|##|##F====JL==##F==J##F====J##|     ##|##F==##7',
    '   ##|   ##| #7 ##|##|#######7   ##|   ##|     ##|     ##|######FJ',
    '   ##|   ##|###7##|##|L====##|   ##|   ##|     ##|     ##|##F===J ',
    '   ##|   L###F###FJ##|#######|   ##|   L######7#######7##|##|     ',
    '   L=J    L==JL==J L=JL======J   L=J    L=====JL======JL=JL=J     '
  )
  $map = @{ '#' = 0x2588; '7' = 0x2557; 'J' = 0x255D; 'L' = 0x255A; 'F' = 0x2554; '=' = 0x2550; '|' = 0x2551 }
  # Night violet to sunset orange, the colours of the picture in AI setup.
  $from = @(124, 120, 255)
  $to = @(255, 170, 110)
  foreach ($row in $rows) {
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append('   ')
    for ($i = 0; $i -lt $row.Length; $i++) {
      $c = [string]$row[$i]
      if ($c -eq ' ') { [void]$sb.Append(' '); continue }
      if (($i % 3) -eq 0 -or $row[$i - 1] -eq ' ' -or $row[$i - 2] -eq ' ') {
        $t = $i / ($row.Length - 1)
        $rgb = foreach ($k in 0..2) { [int]($from[$k] + ($to[$k] - $from[$k]) * $t) }
        [void]$sb.Append($script:UiEsc + '[38;2;' + ($rgb -join ';') + 'm')
      }
      [void]$sb.Append([char]$map[$c])
    }
    [void]$sb.Append($script:UiEsc + '[0m')
    Write-Host $sb.ToString()
  }
}

# Old console windows can open with the blocky raster font, which has no smooth
# line characters. Use Consolas there. Windows Terminal ignores this.
function Set-ProFont {
  try {
    Add-Type -Namespace TwistClip -Name ConsoleFont -ErrorAction Stop -MemberDefinition @'
[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
public struct Info { public uint Size; public uint Index; public short X; public short Y; public int Family; public int Weight;
  [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string Face; }
[DllImport("kernel32.dll")] static extern IntPtr GetStdHandle(int n);
[DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern bool GetCurrentConsoleFontEx(IntPtr h, bool max, ref Info i);
[DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern bool SetCurrentConsoleFontEx(IntPtr h, bool max, ref Info i);
public static void Smooth() {
  IntPtr h = GetStdHandle(-11);
  Info i = new Info(); i.Size = (uint)Marshal.SizeOf(i);
  if (!GetCurrentConsoleFontEx(h, false, ref i) || (i.Family & 4) != 0) return;
  i.Index = 0; i.X = 0; i.Y = 18; i.Family = 54; i.Weight = 400; i.Face = "Consolas";
  SetCurrentConsoleFontEx(h, false, ref i);
}
'@
    [TwistClip.ConsoleFont]::Smooth()
  } catch {}
}

$git = Get-Command 'git.exe' -ErrorAction SilentlyContinue
if (-not $git) { $git = Get-Command 'git' -ErrorAction SilentlyContinue }
$hasGitRepo = (Test-Path -LiteralPath (Join-Path $Root '.git')) -and ($null -ne $git)

function Get-AppVersion {
  $value = ''
  $pyproj = Join-Path $Root 'pyproject.toml'
  if (Test-Path -LiteralPath $pyproj -PathType Leaf) {
    try {
      foreach ($line in (Get-Content -LiteralPath $pyproj -ErrorAction Stop)) {
        if ($line -match '^\s*version\s*=\s*"([^"]+)"') { $value = $Matches[1]; break }
      }
    } catch {}
  }
  if (-not $value) { $value = '0.0.0' }
  return $value
}

function Get-BuildLabel {
  $short = 'dev'
  if ($hasGitRepo) {
    try {
      $out = & $git.Source -C $Root rev-parse --short HEAD 2>$null
      if ($LASTEXITCODE -eq 0 -and $out) {
        $line = ($out | Select-Object -First 1)
        if ($line) { $short = $line.ToString().Trim() }
      }
    } catch {}
  } else {
    # A copy installed from a zip has no git history, only the version stamp.
    $stampFile = Join-Path $Root '.twistclip-version'
    if (Test-Path -LiteralPath $stampFile -PathType Leaf) {
      $line = [string](Get-Content -LiteralPath $stampFile -TotalCount 1)
      if ($line -match '^[0-9a-f]{40}') { $short = $line.Substring(0, 7) }
    }
  }
  return $short
}

function Write-Banner {
  if ($script:UiPro) {
    Set-ProFont
    Write-Host ''
    Write-ProLogo
    Write-Host ''
    Write-Host ('   ' + $script:UiEsc + '[48;2;245;245;247m' + $script:UiEsc + '[38;2;17;18;20m PRO ' + $script:UiEsc + '[0m') -NoNewline
    Write-Ui '  Make a zip to share with friends.          ' 'White' -NoNewline
    Write-Ui (("v{0} {1} {2}" -f (Get-AppVersion), $script:UiGlyph.Todo, (Get-BuildLabel)).PadLeft(18)) 'DarkGray'
    Write-Host ''
    return
  }
  Write-Host ''
  foreach ($row in @(
    ' _________          _______  _____ _______ _____ _      _____ _____',
    '|__   __\ \        / /_   _|/ ____|__   __/ ____| |    |_   _|  __ \',
    '   | |   \ \  /\  / /  | | | (___    | | | |    | |      | | | |__) |',
    '   | |    \ \/  \/ /   | |  \___ \   | | | |    | |      | | |  ___/',
    '   | |     \  /\  /   _| |_ ____) |  | | | |____| |____ _| |_| |',
    '   |_|      \/  \/   |_____|_____/   |_|  \_____|______|_____|_|'
  )) {
    Write-Host ("  " + $row) -ForegroundColor Cyan
  }
  Write-Host ''
  Write-Host ("  TWISTCLIP PRO   v{0}   build {1}" -f (Get-AppVersion), (Get-BuildLabel)) -ForegroundColor White
  Write-Host '  Share Zip Builder' -ForegroundColor DarkGray
  Write-Host ''
}

function Write-Rule([string]$Char = '-', [string]$Color = 'DarkGray') {
  Write-Host ("  " + ($Char * 68)) -ForegroundColor $Color
}

function Write-Field([string]$Label, [string]$Value, [string]$Color = 'White') {
  Write-Host ("  {0,-10} " -f ($Label + ':')) -ForegroundColor DarkGray -NoNewline
  Write-Host $Value -ForegroundColor $Color
}

Write-Banner

function Test-Included([string]$rel) {
  $norm = $rel -replace '\\', '/'
  if ($norm -match '(^|/)(\.git|\.venv|venv|node_modules|data|dist|build|__pycache__|\.pytest_cache|\.ruff_cache|\.freebuff|research|twistclip\.egg-info)(/|$)') {
    return $false
  }
  if ($norm -match '^(docs|reports|desktop|setup)/') { return $false }
  if (-not $IncludeTests -and $norm -match '^tests/') { return $false }
  # Root-level scratch files and developer one-offs.
  if ($norm -match '^_[^/]+$') { return $false }
  if ($norm -eq 'MYFACELESSAI_DASHBOARD_ANALYSIS.md') { return $false }
  if ($norm -eq 'rea-dashboard.evidence.json') { return $false }
  if ($norm -eq '.env' -or $norm -eq 'server.log') { return $false }
  if ($norm -match '\.(log|db|sqlite3|pyc)$') { return $false }
  # Videos and sounds left in the main folder are the person's own, not the app's.
  if ($norm -match '^[^/]+\.(mp4|mov|mkv|webm|avi|m4v|mp3|wav|m4a)$') { return $false }
  return $true
}

$stamp = [Guid]::NewGuid().ToString('N').Substring(0, 8)
$stageOuter = Join-Path $env:TEMP "twistclip-share-$stamp"
$stageRoot = Join-Path $stageOuter 'TwistClip'
$exitCode = 0

try {
  New-Item -ItemType Directory -Path $stageRoot -Force | Out-Null

  Show-Busy 'Collecting the app files'
  # ---- collect the file list --------------------------------------------- #
  $paths = New-Object System.Collections.Generic.List[string]
  if ($hasGitRepo) {
    $listed = & $git.Source -C $Root -c core.quotepath=false ls-files --cached --others --exclude-standard 2>$null
    if ($LASTEXITCODE -ne 0) { throw "git ls-files failed while listing project files." }
    foreach ($line in $listed) {
      $rel = $line.ToString().Trim()
      if ($rel) { $paths.Add($rel) }
    }
  } else {
    $excludeDirs = @('.git', '.venv', 'venv', 'node_modules', 'data', 'dist', 'build', '__pycache__', '.pytest_cache', '.ruff_cache', '.freebuff', 'research', 'twistclip.egg-info')
    $stack = New-Object System.Collections.Stack
    $stack.Push(@('', $Root))
    while ($stack.Count -gt 0) {
      $item = $stack.Pop()
      $prefix = [string]$item[0]
      $dir = [string]$item[1]
      foreach ($entry in (Get-ChildItem -LiteralPath $dir -Force)) {
        $rel = if ($prefix) { "$prefix/$($entry.Name)" } else { $entry.Name }
        if ($entry.PSIsContainer) {
          if ($excludeDirs -contains $entry.Name) { continue }
          $stack.Push(@($rel, $entry.FullName))
        } else {
          $paths.Add($rel)
        }
      }
    }
  }

  # ---- copy the files we want -------------------------------------------- #
  $copied = 0
  foreach ($rel in ($paths | Sort-Object -Unique)) {
    $norm = $rel -replace '\\', '/'
    if (-not (Test-Included $norm)) { continue }
    $src = Join-Path $Root ($norm -replace '/', '\')
    if (-not (Test-Path -LiteralPath $src -PathType Leaf)) { continue }
    $dst = Join-Path $stageRoot ($norm -replace '/', '\')
    $dstDir = Split-Path -Parent $dst
    if ($dstDir -and -not (Test-Path -LiteralPath $dstDir)) {
      New-Item -ItemType Directory -Path $dstDir -Force | Out-Null
    }
    Copy-Item -LiteralPath $src -Destination $dst -Force
    $copied++
  }

  # ---- sanity check ------------------------------------------------------ #
  foreach ($req in @(
    'Start-TwistClip.bat',
    'HOW-TO-INSTALL-TWISTCLIP.txt',
    'scripts\start.ps1',
    'scripts\update-source.json',
    'pyproject.toml',
    'apps\api\main.py',
    'twistclip\cli.py'
  )) {
    if (-not (Test-Path -LiteralPath (Join-Path $stageRoot $req) -PathType Leaf)) {
      throw "The project is missing $req; the share zip was not created."
    }
  }

  Done ("{0} app files collected" -f $copied)
  Done 'Your keys, projects and videos are left out'

  # ---- version stamp (commit the zip was built from) --------------------- #
  $head = ''
  $dirty = $null
  if ($hasGitRepo) {
    $out = & $git.Source -C $Root rev-parse HEAD 2>$null
    if ($LASTEXITCODE -eq 0 -and $out) {
      $line = ($out | Select-Object -First 1)
      if ($line) { $head = $line.ToString().Trim() }
    }
    $dirty = & $git.Source -C $Root status --porcelain --untracked-files=no 2>$null
  }
  if ($head -match '^[0-9a-f]{40}$') {
    Set-Content -LiteralPath (Join-Path $stageRoot '.twistclip-version') -Value $head -Encoding ASCII
  }

  Show-Busy 'Building the zip'
  # ---- build the zip ----------------------------------------------------- #
  if (-not $Output) {
    $dist = Join-Path $Root 'dist'
    if (-not (Test-Path -LiteralPath $dist)) { New-Item -ItemType Directory -Path $dist -Force | Out-Null }
    $Output = Join-Path $dist ("TwistClip-share-" + (Get-Date -Format 'yyyyMMdd-HHmm') + '.zip')
  }
  $Output = [System.IO.Path]::GetFullPath($Output)
  $outDir = Split-Path -Parent $Output
  if ($outDir -and -not (Test-Path -LiteralPath $outDir)) {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
  }
  if (Test-Path -LiteralPath $Output) { Remove-Item -LiteralPath $Output -Force }
  [System.IO.Compression.ZipFile]::CreateFromDirectory(
    $stageRoot,
    $Output,
    [System.IO.Compression.CompressionLevel]::Optimal,
    $true
  )

  # ---- tell the person what happened ------------------------------------- #
  $zipFile = Get-Item -LiteralPath $Output
  $sizeMb = [Math]::Round($zipFile.Length / 1MB, 1)
  $zipDir = Split-Path -Parent $Output
  $buildLabel = if ($head -match '^[0-9a-f]{40}$') { $head.Substring(0, 7) } else { Get-BuildLabel }
  $appVersion = Get-AppVersion
  $dirtyNow = $false
  if ($hasGitRepo -and $dirty) { $dirtyNow = $true }
  if ($script:UiPro) {
    Done 'Zip built'
    Write-Host ''
    $g = $script:UiGlyph
    Write-Ui ('  ' + $g.TL + ($g.H * 68) + $g.TR) 'DarkCyan'
    Write-Ui ('  ' + $g.V) 'DarkCyan' -NoNewline
    Write-Ui ('  ' + 'YOUR SHARE ZIP IS READY'.PadRight(66)) 'Green' -NoNewline
    Write-Ui $g.V 'DarkCyan'
    Write-CardRow 'File' $zipFile.Name 'Cyan'
    Write-CardRow 'Size' ("{0} MB, {1} files" -f $sizeMb, $copied)
    Write-CardRow 'Version' ("v{0} (build {1})" -f $appVersion, $buildLabel)
    Write-Ui ('  ' + $g.BL + ($g.H * 68) + $g.BR) 'DarkCyan'
    Write-Host ''
    Say '   Find it in this folder:' 'DarkGray'
    Say ('   ' + $zipDir) 'Cyan'
    Write-Host ''
    Say '   Send the zip to your friends. They unzip it and double-click'
    Say '   Start-TwistClip.bat.'
  } else {
    Write-Host ''
    Write-Rule '=' 'DarkCyan'
    Write-Host '   SHARE ZIP READY' -ForegroundColor Green
    Write-Field 'Zip file' $Output 'Cyan'
    Write-Field 'Folder' $zipDir 'White'
    Write-Field 'Size' ("{0} MB, {1} files" -f $sizeMb, $copied) 'White'
    Write-Field 'Version' ("v{0}  (build {1})" -f $appVersion, $buildLabel) 'White'
    Write-Rule '=' 'DarkCyan'
    Write-Host ''
    Say "  Send this zip to your friends. They unzip it and double-click Start-TwistClip.bat."
    Say "  The zip is in the Folder shown above." 'DarkGray'
  }
  if ($hasGitRepo -and $dirty) {
    Say ""
    Say "   Note: you have uncommitted code changes. They are in this zip, but" 'Yellow'
    Say "   friends' updates only include them after you commit and push." 'Yellow'
  }

  # ---- update prompt explanation ----------------------------------------- #
  $repoUrl = ''
  $branch = 'main'
  $sourceFile = Join-Path $Root 'scripts\update-source.json'
  if (Test-Path -LiteralPath $sourceFile -PathType Leaf) {
    try {
      $cfg = Get-Content -LiteralPath $sourceFile -Raw | ConvertFrom-Json
      if ($cfg.repo) { $repoUrl = [string]$cfg.repo }
      if ($cfg.branch) { $branch = [string]$cfg.branch }
    } catch {}
  }
  if ($repoUrl) {
    Say ""
    Say "   Updates: friends' copies check GitHub each time they start and ask" 'DarkGray'
    Say "   before installing. They check $($repoUrl -replace '^https://|\.git$', '') ($branch)." 'DarkGray'
    if (-not $NoNetwork) { Show-Busy 'Checking that friends can get updates' }
    $isPublic = $null
    if (-not $NoNetwork -and $repoUrl -match 'github\.com[/:]([^/]+)/([^/]+?)(?:\.git)?/?$') {
      $owner = $Matches[1]
      $name = $Matches[2]
      try {
        $resp = Invoke-RestMethod -Uri "https://api.github.com/repos/$owner/$name" -UserAgent 'TwistClip' -TimeoutSec 6 -ErrorAction Stop
        $isPublic = -not [bool]$resp.private
      } catch {
        $isPublic = $false
      }
    }
    if ($isPublic -eq $true) {
      Say "   The project is public, so friends can get your updates." 'Green'
    } elseif ($isPublic -eq $false) {
      Say "   Important: this GitHub project is private, or could not be checked." 'Yellow'
      Say "   Friends cannot download updates until it is public. On GitHub:" 'Yellow'
      Say "   Settings > General > Danger Zone > Change visibility > Public." 'Yellow'
    }
  }

  # The finally block below cleans up the temporary staging folder.
} catch {
  Say ""
  Say "   XX  $($_.Exception.Message)" 'Red'
  $exitCode = 1
} finally {
  if ($stageOuter -and (Test-Path -LiteralPath $stageOuter)) {
    Remove-Item -LiteralPath $stageOuter -Recurse -Force -ErrorAction SilentlyContinue
  }
}
Clear-Busy
exit $exitCode
