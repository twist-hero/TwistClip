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

function Say([string]$Text, [string]$Color = 'Gray') { Write-Host $Text -ForegroundColor $Color }

$git = Get-Command 'git.exe' -ErrorAction SilentlyContinue
if (-not $git) { $git = Get-Command 'git' -ErrorAction SilentlyContinue }
$hasGitRepo = (Test-Path -LiteralPath (Join-Path $Root '.git')) -and ($null -ne $git)

function Test-Included([string]$rel) {
  $norm = $rel -replace '\\', '/'
  if ($norm -match '(^|/)(\.git|\.venv|venv|node_modules|data|dist|build|__pycache__|\.pytest_cache|\.ruff_cache|\.freebuff|research|twistclip\.egg-info)(/|$)') {
    return $false
  }
  if ($norm -match '^(docs|reports|desktop)/') { return $false }
  if (-not $IncludeTests -and $norm -match '^tests/') { return $false }
  # Root-level scratch files and developer one-offs.
  if ($norm -match '^_[^/]+$') { return $false }
  if ($norm -eq 'MYFACELESSAI_DASHBOARD_ANALYSIS.md') { return $false }
  if ($norm -eq 'rea-dashboard.evidence.json') { return $false }
  if ($norm -eq '.env' -or $norm -eq 'server.log') { return $false }
  if ($norm -match '\.(log|db|sqlite3|pyc)$') { return $false }
  return $true
}

$stamp = [Guid]::NewGuid().ToString('N').Substring(0, 8)
$stageOuter = Join-Path $env:TEMP "twistclip-share-$stamp"
$stageRoot = Join-Path $stageOuter 'TwistClip'
$exitCode = 0

try {
  New-Item -ItemType Directory -Path $stageRoot -Force | Out-Null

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
  $sizeMb = [Math]::Round((Get-Item -LiteralPath $Output).Length / 1MB, 1)
  Say ""
  Say "Share zip created:" 'Green'
  Say "  $Output" 'White'
  Say "  $sizeMb MB, $copied files" 'Gray'
  Say ""
  Say "Send this zip to your friends. They unzip it and double-click Start-TwistClip.bat."
  if ($head -match '^[0-9a-f]{40}$') {
    Say "Installed version: $($head.Substring(0, 7))"
  }
  if ($hasGitRepo -and $dirty) {
    Say ""
    Say "Note: you have uncommitted code changes. They are included in this zip," 'Yellow'
    Say "      but friends' automatic updates only pick them up after you commit and push." 'Yellow'
  }

  # ---- automatic updates explanation ------------------------------------- #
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
    Say "Automatic updates: friends' copies check $repoUrl ($branch) every time they start."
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
      Say "Repo is public: push new commits to '$branch' and friends get them on their next start." 'Green'
    } elseif ($isPublic -eq $false) {
      Say "Important: this GitHub repo is private (or could not be checked)." 'Yellow'
      Say "Friends cannot download automatic updates until the repo is public:" 'Yellow'
      Say "GitHub -> repository -> Settings -> General -> Danger Zone -> Change visibility -> Public." 'Yellow'
    }
  }

  # The finally block below cleans up the temporary staging folder.
} catch {
  Say ""
  Say "XX  $($_.Exception.Message)" 'Red'
  $exitCode = 1
} finally {
  if ($stageOuter -and (Test-Path -LiteralPath $stageOuter)) {
    Remove-Item -LiteralPath $stageOuter -Recurse -Force -ErrorAction SilentlyContinue
  }
}
exit $exitCode
