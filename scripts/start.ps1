#requires -Version 5.1
<#
  TwistClip one-click launcher for Windows.

  Started by Start-TwistClip.bat. What it does, in order:
    1. If TwistClip is already running on this PC, just opens the browser.
    2. Checks GitHub for a newer version and prompts to install it
       (git pull for git clones, archive download for zip installs).
    3. Finds Python 3.11+ (or installs Python 3.12 for the current user).
    4. Creates .venv in the project folder and installs the Python packages.
    5. Finds ffmpeg/ffprobe (or downloads a static build into LocalAppData).
    6. Starts the web app and opens it in the default browser.

  Everything is installed per-user, so no administrator password is needed.
  The install work is done only once; later runs start in a couple of seconds.
  User data and API keys live in %LOCALAPPDATA%\TWISTCLIP, so updates never
  touch them.

  Optional arguments (mostly for testing):
    -Port 8090     use a specific port instead of 8080 (or the next free one)
    -NoBrowser     do not open the browser
    -NoPause       never wait for Enter on failure
    -SkipUpdate    do not check GitHub for updates on this launch
    -UpdateOnly    check/install updates and exit (nothing else)
    -PromptUpdate  ask before installing when used with -UpdateOnly
#>
[CmdletBinding()]
param(
  [int]$Port = 0,
  [switch]$NoBrowser,
  [switch]$NoPause,
  [switch]$SkipUpdate,
  [switch]$UpdateOnly,
  [switch]$PromptUpdate
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

# --------------------------------------------------------------------------- #
# Look: colours and line characters
#
# The pro look needs a real console window with colour support that is wide
# enough. Everything else (piped output, old consoles, NO_COLOR) gets plain text.
# This file stays ASCII, so special characters are built from their codes.
# --------------------------------------------------------------------------- #

$script:UiPro = $false
try {
  $script:UiPro = (-not [Console]::IsOutputRedirected) -and
    [bool]$Host.UI.SupportsVirtualTerminal -and
    (-not $env:NO_COLOR) -and
    ([int][Console]::WindowWidth -ge 76)
} catch { $script:UiPro = $false }

$script:UiEsc = [string][char]27
$script:UiInCard = $false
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
$script:UiGlyph = @{ H = '-'; V = '|'; TL = '+'; TR = '+'; BL = '+'; BR = '+'; Full = '#'; Run = '='; Head = '>'; Empty = '.'; BarL = '['; BarR = ']'; Done = '[x] '; Now = '[>] '; Todo = '[ ] ' }
if ($script:UiPro) {
  $full = [string][char]0x2588
  $dot = [string][char]0x25CF
  $script:UiGlyph = @{
    H = [string][char]0x2500; V = [string][char]0x2502
    TL = [string][char]0x250C; TR = [string][char]0x2510; BL = [string][char]0x2514; BR = [string][char]0x2518
    Full = $full; Run = $full; Head = $full; Empty = [string][char]0x2591; BarL = ''; BarR = ''
    Done = ([string][char]0x221A + ' '); Now = ($dot + ' '); Todo = ([string][char]0x00B7 + ' ')
  }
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

function Write-Mark([string]$Plain, [int]$Code, [string]$Text, [string]$Color) {
  Clear-Busy
  if ($script:UiPro) {
    Write-Ui ('   ' + [string][char]$Code + '  ') $Color -NoNewline
    $textColor = $Color
    if ($Color -eq 'Green') { $textColor = 'White' }
    Write-Ui $Text $textColor
  } else {
    Write-Host ('    [' + $Plain + '] ' + $Text) -ForegroundColor $Color
  }
}

function Say([string]$Text, [string]$Color = 'Gray') {
  Clear-Busy
  if ($script:UiPro -and $Text.StartsWith('    ')) { $Text = '  ' + $Text }
  Write-Ui $Text $Color
}
function Step([string]$Text) { Clear-Busy; Write-Host ""; Write-Ui ("  > " + $Text) 'Cyan' }
function Ok([string]$Text) { Write-Mark 'ok' 0x221A $Text 'Green' }
function Warn([string]$Text) { Write-Mark '!!' 0x0021 $Text 'Yellow' }
function Fail([string]$Text) { Write-Mark 'XX' 0x00D7 $Text 'Red' }

function Fatal([string]$Message) {
  Fail $Message
  if (-not $NoPause) {
    try { Read-Host "Press Enter to close" | Out-Null } catch {}
  }
  exit 1
}

# --------------------------------------------------------------------------- #
# Banner and status helpers
# --------------------------------------------------------------------------- #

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
  if (-not $value) {
    $models = Join-Path $Root 'twistclip\domain\models.py'
    if (Test-Path -LiteralPath $models -PathType Leaf) {
      try {
        foreach ($line in (Get-Content -LiteralPath $models -ErrorAction Stop)) {
          if ($line -match 'ENGINE_VERSION\s*=\s*"([^"]+)"') { $value = $Matches[1]; break }
        }
      } catch {}
    }
  }
  if (-not $value) { $value = '0.0.0' }
  return $value
}

function Get-DataDir {
  if ($env:TWISTCLIP_DATA) { return $env:TWISTCLIP_DATA }
  if ($env:LOCALAPPDATA) { return (Join-Path $env:LOCALAPPDATA 'TWISTCLIP') }
  return (Join-Path $HOME 'AppData\Local\TWISTCLIP')
}

function Write-Field([string]$Label, [string]$Value, [string]$Color = 'White') {
  if ($script:UiPro) {
    if ($script:UiInCard) {
      $room = 53
      if ($Value.Length -gt $room) { $Value = $Value.Substring(0, 17) + '...' + $Value.Substring($Value.Length - ($room - 20)) }
      Write-Ui ('  ' + $script:UiGlyph.V) 'DarkCyan' -NoNewline
      Write-Ui ('  {0,-11}' -f $Label) 'DarkGray' -NoNewline
      Write-Ui $Value.PadRight($room + 2) $Color -NoNewline
      Write-Ui $script:UiGlyph.V 'DarkCyan'
      return
    }
    Write-Ui ('   {0,-11}' -f $Label) 'DarkGray' -NoNewline
    Write-Ui $Value $Color
    return
  }
  Write-Host ("  {0,-10} " -f ($Label + ':')) -ForegroundColor DarkGray -NoNewline
  Write-Host $Value -ForegroundColor $Color
}

function Write-Rule([string]$Char = '-', [string]$Color = 'DarkGray') {
  if ($script:UiPro) { $Char = $script:UiGlyph.H }
  Write-Ui ("  " + ($Char * 68)) $Color
}

# --------------------------------------------------------------------------- #
# Console UI helpers (update panels, progress spinner, ClipsAI cancel)
# --------------------------------------------------------------------------- #

$script:UiCanAnimate = $true
$script:UiCanReadKeys = $true
try { $script:UiCanAnimate = -not [Console]::IsOutputRedirected } catch { $script:UiCanAnimate = $false }
try { $script:UiCanReadKeys = -not [Console]::IsInputRedirected } catch { $script:UiCanReadKeys = $false }
$script:UiCanPosition = $false
if ($script:UiCanAnimate) {
  try {
    if (-not [Console]::IsOutputRedirected) {
      $null = [Console]::CursorTop
      $script:UiCanPosition = $true
    }
  } catch { $script:UiCanPosition = $false }
}
$script:UiSpinnerActive = $false
$script:UiSpinnerLen = 0
$script:UiPanelActive = $false
$script:UiPanelTop = -1
$script:UiPanelRows = 5
$script:UiPanelLineWidth = 0
$script:UiPanelContentWidth = 0

function Write-UiBoxTop([string]$Color = 'DarkCyan') {
  Clear-Busy
  $g = $script:UiGlyph
  Write-Ui ('  ' + $g.TL + ($g.H * 68) + $g.TR) $Color
}

function Write-UiBoxTitle([string]$Title, [string]$Color = 'Cyan') {
  $text = [string]$Title
  if ($text.Length -gt 64) { $text = $text.Substring(0, 64) }
  $g = $script:UiGlyph
  Write-Ui ('  ' + $g.V + '  ' + $text.PadRight(64) + '  ' + $g.V) $Color
}

function Write-UiBoxBottom([string]$Color = 'DarkCyan') {
  $g = $script:UiGlyph
  Write-Ui ('  ' + $g.BL + ($g.H * 68) + $g.BR) $Color
}

function Get-UiConsoleWidth {
  $w = 100
  try {
    $cw = [int][Console]::WindowWidth
    if ($cw -gt 0) { $w = $cw }
  } catch {}
  return $w
}

function Format-UiElapsed([int]$Seconds) {
  if ($Seconds -lt 0) { $Seconds = 0 }
  $m = [int][Math]::Floor($Seconds / 60)
  $s = $Seconds % 60
  return ('{0:00}:{1:00}' -f $m, $s)
}

function Limit-UiText([string]$Text, [int]$Max) {
  if ($Max -le 0) { return '' }
  $t = Format-UiDetail $Text
  if ($t.Length -le $Max) { return $t }
  if ($Max -le 3) { return $t.Substring(0, $Max) }
  return ($t.Substring(0, $Max - 3) + '...')
}

function Write-UiSegments {
  param([object[]]$Segments, [switch]$NoNewline)
  foreach ($seg in $Segments) {
    $text = [string]$seg.Text
    if ($text.Length -eq 0) { continue }
    Write-Ui $text ([string]$seg.Color) -NoNewline
  }
  if (-not $NoNewline) { Write-Host '' }
}

function New-UiBoxedRow {
  param([object[]]$Content, [int]$ContentWidth)
  $out = @()
  $out += @{ Text = ('  ' + $script:UiGlyph.V + ' '); Color = 'DarkGray' }
  $used = 0
  foreach ($seg in $Content) {
    if ($used -ge $ContentWidth) { break }
    $text = [string]$seg.Text
    if ($text.Length -eq 0) { continue }
    $allow = $ContentWidth - $used
    if ($text.Length -gt $allow) { $text = $text.Substring(0, $allow) }
    $out += @{ Text = $text; Color = $seg.Color }
    $used += $text.Length
  }
  if ($used -lt $ContentWidth) {
    $out += @{ Text = (' ' * ($ContentWidth - $used)); Color = $null }
  }
  $out += @{ Text = (' ' + $script:UiGlyph.V); Color = 'DarkGray' }
  return $out
}

function New-UiBarSegments {
  param([int]$Percent, [int]$BarWidth, [int]$Tick)
  if ($BarWidth -lt 4) { $BarWidth = 4 }
  $segs = @()
  $g = $script:UiGlyph
  $segs += @{ Text = $g.BarL; Color = 'DarkGray' }
  $chars = @()
  $colors = @()
  for ($i = 0; $i -lt $BarWidth; $i++) {
    $chars += $g.Empty
    $colors += 'DarkGray'
  }
  if ($Percent -ge 0) {
    $p = [int][Math]::Max(0, [Math]::Min(100, $Percent))
    $filled = [int][Math]::Floor(($p * $BarWidth) / 100)
    if ($filled -gt $BarWidth) { $filled = $BarWidth }
    for ($i = 0; $i -lt $filled; $i++) {
      $chars[$i] = $g.Full
      $colors[$i] = 'Cyan'
    }
    if ($filled -lt $BarWidth) {
      $chars[$filled] = $g.Head
      $colors[$filled] = 'White'
    }
  } else {
    $span = 5
    if ($span -gt $BarWidth) { $span = $BarWidth }
    $travel = $BarWidth - $span
    $pos = 0
    if ($travel -gt 0) {
      $cycle = $travel * 2
      $pos = $Tick % $cycle
      if ($pos -gt $travel) { $pos = $cycle - $pos }
    }
    for ($i = 0; $i -lt $span; $i++) {
      $idx = $pos + $i
      if ($idx -ge 0 -and $idx -lt $BarWidth) {
        if ($i -eq ($span - 1)) {
          $chars[$idx] = $g.Head
          $colors[$idx] = 'White'
        } else {
          $chars[$idx] = $g.Run
          $colors[$idx] = 'Cyan'
        }
      }
    }
  }
  $run = ''
  $runColor = ''
  for ($i = 0; $i -lt $BarWidth; $i++) {
    if ($run.Length -gt 0 -and $colors[$i] -ne $runColor) {
      $segs += @{ Text = $run; Color = $runColor }
      $run = ''
    }
    $run += [string]$chars[$i]
    $runColor = $colors[$i]
  }
  if ($run.Length -gt 0) { $segs += @{ Text = $run; Color = $runColor } }
  $segs += @{ Text = $g.BarR; Color = 'DarkGray' }
  return $segs
}

function Get-UiPipStage([string[]]$Lines) {
  $phase = 0
  if (-not $Lines) { return 0 }
  foreach ($line in $Lines) {
    $t = ([string]$line).ToLowerInvariant()
    if (-not $t) { continue }
    if ($t -match 'successfully installed') {
      $phase = 3
    } elseif ($t -match 'installing collected packages|building wheel|building wheels|created wheel|preparing metadata|running setup\.py') {
      if ($phase -lt 2) { $phase = 2 }
    } elseif ($t -match 'collecting |downloading |using cached|looking in indexes|obtaining |requirement already satisfied|fetching|saved ') {
      if ($phase -lt 1) { $phase = 1 }
    }
  }
  return $phase
}

function Write-UiSpinner {
  param(
    [string]$Frame,
    [string]$Message,
    [string]$Title = '',
    [int]$Elapsed = -1,
    [int]$Percent = -1,
    [int]$Tick = 0,
    [string[]]$Stages = @(),
    [int]$StageIndex = -1,
    [string]$Detail = '',
    [switch]$AllowCancel
  )
  if (-not $script:UiCanAnimate) { return }
  Clear-Busy
  if ($script:UiCanPosition -and $Title) {
    $panelDone = $false
    try {
      $inner = 92
      $contentWidth = 90
      $lineWidth = 96
      if ($script:UiPanelActive) {
        $lineWidth = [int]$script:UiPanelLineWidth
        $contentWidth = [int]$script:UiPanelContentWidth
        $inner = $lineWidth - 4
      } else {
        $cw = Get-UiConsoleWidth
        if ($cw -lt 100) { $inner = $cw - 6 }
        if ($inner -lt 4) { $inner = 4 }
        $contentWidth = $inner - 2
        if ($contentWidth -lt 2) { $contentWidth = 2 }
        $lineWidth = $inner + 4
      }

      $detailText = Limit-UiText $Detail $contentWidth
      if (-not $detailText) { $detailText = 'Working...' }
      $detailSegs = @()
      $detailSegs += @{ Text = ' '; Color = $null }
      $detailSegs += @{ Text = $detailText; Color = 'Gray' }

      $stepSegs = @()
      $stepSegs += @{ Text = ' '; Color = $null }
      if ($Stages -and $Stages.Count -gt 0 -and $StageIndex -ge 0) {
        for ($i = 0; $i -lt $Stages.Count; $i++) {
          $name = Limit-UiText $Stages[$i] 18
          if (-not $name) { continue }
          if ($i -gt 0) { $stepSegs += @{ Text = '  '; Color = $null } }
          if ($StageIndex -gt $i) {
            $stepSegs += @{ Text = $script:UiGlyph.Done; Color = 'DarkGray' }
            $stepSegs += @{ Text = $name; Color = 'Gray' }
          } elseif ($StageIndex -eq $i) {
            $stepSegs += @{ Text = $script:UiGlyph.Now; Color = 'Cyan' }
            $stepSegs += @{ Text = $name; Color = 'Cyan' }
          } else {
            $stepSegs += @{ Text = $script:UiGlyph.Todo; Color = 'DarkGray' }
            $stepSegs += @{ Text = $name; Color = 'DarkGray' }
          }
        }
      } else {
        $stepSegs += @{ Text = 'Working...'; Color = 'DarkGray' }
      }

      $barWidth = 24
      if ($contentWidth -lt 72) { $barWidth = 16 }
      if ($contentWidth -lt 54) { $barWidth = 10 }
      if ($contentWidth -lt 38) { $barWidth = 6 }
      if ($contentWidth -lt 30) { $barWidth = 4 }
      $pctText = ' -- '
      if ($Percent -ge 0) { $pctText = ('{0,3}%' -f [int][Math]::Min(100, $Percent)) }
      $timeText = Format-UiElapsed $Elapsed
      $rightText = ''
      if ($AllowCancel) { $rightText = 'C to cancel' }
      $leftLen = 1 + 1 + 2 + $timeText.Length + 2 + ($barWidth + 2) + 1 + $pctText.Length
      if (($leftLen + $rightText.Length) -ge $contentWidth) { $rightText = '' }
      $gap = $contentWidth - $leftLen - $rightText.Length
      if ($gap -lt 0) { $gap = 0 }

      $statusSegs = @()
      $statusSegs += @{ Text = ' '; Color = $null }
      $statusSegs += @{ Text = $Frame; Color = 'Cyan' }
      $statusSegs += @{ Text = '  '; Color = $null }
      $statusSegs += @{ Text = $timeText; Color = 'White' }
      $statusSegs += @{ Text = '  '; Color = $null }
      $barSegs = New-UiBarSegments -Percent $Percent -BarWidth $barWidth -Tick $Tick
      foreach ($b in $barSegs) { $statusSegs += $b }
      $statusSegs += @{ Text = ' '; Color = $null }
      $statusSegs += @{ Text = $pctText; Color = 'White' }
      if ($rightText) {
        $statusSegs += @{ Text = (' ' * $gap); Color = $null }
        $statusSegs += @{ Text = $rightText; Color = 'DarkGray' }
      }

      $row1 = New-UiBoxedRow -Content $statusSegs -ContentWidth $contentWidth
      $row2 = New-UiBoxedRow -Content $stepSegs -ContentWidth $contentWidth
      $row3 = New-UiBoxedRow -Content $detailSegs -ContentWidth $contentWidth

      if (-not $script:UiPanelActive) {
        $cleanTitle = Limit-UiText $Title ($inner - 5)
        $topSegs = @()
        if ($cleanTitle) {
          $g = $script:UiGlyph
          $labelPart = '-- ' + $cleanTitle + ' '
          $dashCount = $inner - $labelPart.Length
          if ($dashCount -lt 0) { $dashCount = 0 }
          $topSegs += @{ Text = ('  ' + $g.TL + ($g.H * 2) + ' '); Color = 'DarkGray' }
          $topSegs += @{ Text = $cleanTitle; Color = 'Cyan' }
          $topSegs += @{ Text = (' ' + ($g.H * $dashCount) + $g.TR); Color = 'DarkGray' }
        } else {
          $topSegs += @{ Text = ('  ' + $script:UiGlyph.TL + ($script:UiGlyph.H * $inner) + $script:UiGlyph.TR); Color = 'DarkGray' }
        }
        $bottomSegs = @(@{ Text = ('  ' + $script:UiGlyph.BL + ($script:UiGlyph.H * $inner) + $script:UiGlyph.BR); Color = 'DarkGray' })
        $script:UiPanelLineWidth = $lineWidth
        $script:UiPanelContentWidth = $contentWidth
        Write-UiSegments $topSegs
        Write-UiSegments $row1
        Write-UiSegments $row2
        Write-UiSegments $row3
        Write-UiSegments $bottomSegs -NoNewline
        $top = [int][Console]::CursorTop - 4
        if ($top -lt 0) { $top = 0 }
        $script:UiPanelTop = $top
        $script:UiPanelActive = $true
      } else {
        $top = [int]$script:UiPanelTop
        [Console]::SetCursorPosition(0, $top + 1)
        Write-UiSegments $row1 -NoNewline
        [Console]::SetCursorPosition(0, $top + 2)
        Write-UiSegments $row2 -NoNewline
        [Console]::SetCursorPosition(0, $top + 3)
        Write-UiSegments $row3 -NoNewline
      }
      $panelDone = $true
    } catch {
      $script:UiCanPosition = $false
      $script:UiPanelActive = $false
    }
    if ($panelDone) {
      $script:UiSpinnerActive = $true
      return
    }
  }
  $max = 100
  try {
    $w = [Console]::WindowWidth
    if ($w -gt 24) { $max = $w - 3 }
  } catch {}
  $line = "  " + $Frame + " " + $Message
  if ($line.Length -gt $max) {
    $over = $line.Length - $max
    $keep = [Math]::Max(0, $Message.Length - $over - 3)
    $Message = $Message.Substring(0, $keep) + '...'
    $line = "  " + $Frame + " " + $Message
  }
  $pad = [Math]::Max(0, [int]$script:UiSpinnerLen - $line.Length)
  try {
    Write-Host -NoNewline "`r  "
    Write-Host -NoNewline $Frame -ForegroundColor Cyan
    Write-Host -NoNewline (" " + $Message + (' ' * $pad)) -ForegroundColor Gray
  } catch {}
  $script:UiSpinnerLen = $line.Length + $pad
  $script:UiSpinnerActive = $true
}

function Clear-UiSpinner {
  if ($script:UiSpinnerActive -and $script:UiCanAnimate) {
    if ($script:UiPanelActive -and $script:UiCanPosition) {
      try {
        $blank = ' ' * [Math]::Max(0, [int]$script:UiPanelLineWidth)
        $top = [int]$script:UiPanelTop
        for ($i = 0; $i -lt $script:UiPanelRows; $i++) {
          $row = $top + $i
          if ($row -ge 0) {
            [Console]::SetCursorPosition(0, $row)
            Write-Host -NoNewline $blank
          }
        }
        if ($top -ge 0) { [Console]::SetCursorPosition(0, $top) }
      } catch {}
    } elseif ($script:UiSpinnerLen -gt 0) {
      try {
        $pad = [Math]::Max(0, [int]$script:UiSpinnerLen)
        Write-Host ("`r" + (' ' * $pad) + "`r") -NoNewline
      } catch {}
    }
  }
  $script:UiSpinnerActive = $false
  $script:UiSpinnerLen = 0
  $script:UiPanelActive = $false
  $script:UiPanelTop = -1
  $script:UiPanelLineWidth = 0
  $script:UiPanelContentWidth = 0
}

function Test-UiCancelKey {
  if (-not $script:UiCanReadKeys) { return $false }
  try {
    if (-not [Console]::KeyAvailable) { return $false }
    $key = [Console]::ReadKey($true)
    if ($key.Key -eq [ConsoleKey]::C -or $key.Key -eq [ConsoleKey]::Escape) { return $true }
    if ($key.KeyChar -ceq 'c' -or $key.KeyChar -ceq 'C') { return $true }
  } catch {}
  return $false
}

function Wait-UiCancel([int]$Seconds) {
  $end = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $end) {
    if (Test-UiCancelKey) { return $true }
    Start-Sleep -Milliseconds 100
  }
  return $false
}

function Format-UiSize([long]$Bytes) {
  if ($Bytes -ge 1073741824) { return ('{0:N1} GB' -f ($Bytes / 1073741824)) }
  if ($Bytes -ge 1048576) { return ('{0:N1} MB' -f ($Bytes / 1048576)) }
  if ($Bytes -ge 1024) { return ('{0:N0} KB' -f ($Bytes / 1024)) }
  return ("$Bytes B")
}

function Format-UiDetail([string]$Text) {
  if (-not $Text) { return '' }
  $s = [string]$Text
  $esc = [string][char]27
  try { $s = $s -replace ($esc + '\[[0-9;?]*[A-Za-z]'), '' } catch {}
  $s = $s -replace '[\x00-\x1f\x7f]', ' '
  $s = $s -replace '[^\x20-\x7E]', ''
  $s = $s -replace '\s+', ' '
  return $s.Trim()
}

function Stop-ProcessTree([System.Diagnostics.Process]$Process) {
  if (-not $Process) { return }
  $processId = 0
  try { $processId = $Process.Id } catch {}
  if ($processId -gt 0) {
    try {
      $taskkill = Join-Path $env:SystemRoot 'System32\taskkill.exe'
      if (-not (Test-Path -LiteralPath $taskkill -PathType Leaf)) { $taskkill = 'taskkill.exe' }
      $si = New-Object System.Diagnostics.ProcessStartInfo
      $si.FileName = $taskkill
      $si.Arguments = "/PID $processId /T /F"
      $si.UseShellExecute = $false
      $si.CreateNoWindow = $true
      $si.RedirectStandardOutput = $true
      $si.RedirectStandardError = $true
      $killer = New-Object System.Diagnostics.Process
      $killer.StartInfo = $si
      if ($killer.Start()) {
        try { [void]$killer.StandardOutput.ReadToEndAsync() } catch {}
        try { [void]$killer.StandardError.ReadToEndAsync() } catch {}
        [void]$killer.WaitForExit(5000)
        try { $killer.Dispose() } catch {}
      }
    } catch {}
  }
  try { if (-not $Process.HasExited) { $Process.Kill() } } catch {}
  try { [void]$Process.WaitForExit(3000) } catch {}
}

function Get-UiLastLine([string[]]$StdErr = @(), [string[]]$StdOut = @()) {
  $all = @()
  if ($StdErr) { $all += @($StdErr) }
  if ($StdOut) { $all += @($StdOut) }
  for ($i = $all.Count - 1; $i -ge 0; $i--) {
    $t = ([string]$all[$i]).Trim()
    if ($t) { return $t }
  }
  return ''
}

function Invoke-UiProcess {
  param(
    [string]$FilePath,
    [string]$Arguments = '',
    [string]$WorkingDirectory = '',
    [string]$Label = '',
    [ValidateSet('tail', 'size')]
    [string]$DetailMode = 'tail',
    [string]$SizeFile = '',
    [long]$TotalBytes = 0,
    [switch]$AllowCancel,
    [int]$TimeoutSec = 0
  )
  $proc = $null
  $outTask = $null
  $errTask = $null
  $outLines = New-Object System.Collections.Generic.List[string]
  $errLines = New-Object System.Collections.Generic.List[string]
  $cancelled = $false
  $timedOut = $false
  $exitCode = -1
  try {
    $si = New-Object System.Diagnostics.ProcessStartInfo
    $si.FileName = $FilePath
    $si.Arguments = $Arguments
    $si.UseShellExecute = $false
    $si.CreateNoWindow = $true
    $si.RedirectStandardOutput = $true
    $si.RedirectStandardError = $true
    if ($WorkingDirectory) { $si.WorkingDirectory = $WorkingDirectory }
    try {
      $si.EnvironmentVariables['GIT_TERMINAL_PROMPT'] = '0'
      $si.EnvironmentVariables['GCM_INTERACTIVE'] = 'never'
    } catch {}
    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $si
    if (-not $proc.Start()) {
      return @{ ExitCode = -1; StdOut = [string[]]@(); StdErr = [string[]]@('could not start process'); Cancelled = $false; TimedOut = $false }
    }
    $outTask = $proc.StandardOutput.ReadLineAsync()
    $errTask = $proc.StandardError.ReadLineAsync()

    if (-not $script:UiCanAnimate -and $Label) {
      Write-Host ("  > " + $Label) -ForegroundColor Cyan
    }

    $started = Get-Date
    $frames = @('|', '/', '-', '\')
    $tick = 0
    $exitSeenAt = $null
    $isPip = ($Label -match '(?i)clipsai|packages|pip')
    $lastPct = 0
    while ($true) {
      while ($outTask -and $outTask.IsCompleted) {
        $line = $null
        try { $line = $outTask.Result } catch { $line = $null }
        if ($null -eq $line) { $outTask = $null; break }
        [void]$outLines.Add([string]$line)
        try { $outTask = $proc.StandardOutput.ReadLineAsync() } catch { $outTask = $null; break }
      }
      while ($errTask -and $errTask.IsCompleted) {
        $line = $null
        try { $line = $errTask.Result } catch { $line = $null }
        if ($null -eq $line) { $errTask = $null; break }
        [void]$errLines.Add([string]$line)
        try { $errTask = $proc.StandardError.ReadLineAsync() } catch { $errTask = $null; break }
      }

      $exited = $false
      try { $proc.Refresh(); $exited = $proc.HasExited } catch { $exited = $true }
      if ($exited -and (-not $outTask) -and (-not $errTask)) { break }
      if ($exited) {
        if (-not $exitSeenAt) { $exitSeenAt = Get-Date }
        elseif (((Get-Date) - $exitSeenAt).TotalSeconds -gt 3) { break }
      }

      $elapsed = [int]((Get-Date) - $started).TotalSeconds
      if ($AllowCancel -and (Test-UiCancelKey)) { $cancelled = $true; break }
      if ($TimeoutSec -gt 0 -and $elapsed -ge $TimeoutSec) { $timedOut = $true; break }

      if ($script:UiCanAnimate) {
        $detail = ''
        $stages = @('Start', 'Run', 'Finish')
        $stageIndex = 0
        $pct = -1
        if ($DetailMode -eq 'size' -and $SizeFile) {
          $stages = @('Connect', 'Download', 'Verify')
          $bytes = 0
          try {
            if (Test-Path -LiteralPath $SizeFile -PathType Leaf) { $bytes = [long](Get-Item -LiteralPath $SizeFile).Length }
          } catch {}
          $sizeText = Format-UiSize $bytes
          if ($TotalBytes -gt 0) {
            $calc = [int][Math]::Floor(($bytes * 100) / $TotalBytes)
            if ($calc -gt 100) { $calc = 100 }
            if ($calc -lt $lastPct) { $calc = $lastPct }
            $lastPct = $calc
            $pct = $calc
          } else {
            $pct = -1
          }
          if ($bytes -le 0) {
            $stageIndex = 0
            $detail = 'Waiting for download to start'
          } elseif ($TotalBytes -gt 0 -and $bytes -ge $TotalBytes) {
            $stageIndex = 2
            $detail = "Downloaded $sizeText - verifying"
          } else {
            $stageIndex = 1
            if ($TotalBytes -gt 0) {
              $detail = "Downloaded $sizeText of $(Format-UiSize $TotalBytes)"
            } else {
              $detail = "Downloaded $sizeText"
            }
          }
        } elseif ($isPip) {
          $stages = @('Prepare', 'Fetch', 'Install', 'Verify')
          $all = @()
          if ($outLines.Count -gt 0) { $all += $outLines.ToArray() }
          if ($errLines.Count -gt 0) { $all += $errLines.ToArray() }
          $stageIndex = Get-UiPipStage ([string[]]$all)
          $basePct = @(6, 26, 68, 93)[$stageIndex]
          $spanPct = @(10, 34, 20, 5)[$stageIndex]
          $growth = 0
          if ($stageIndex -eq 0) {
            $growth = [Math]::Min($spanPct, $elapsed)
          } elseif ($stageIndex -eq 1) {
            $growth = [Math]::Min($spanPct, [int]($outLines.Count + $errLines.Count + ($elapsed / 2)))
          } elseif ($stageIndex -eq 2) {
            $growth = [Math]::Min($spanPct, [int]$elapsed)
          } else {
            $growth = $spanPct
          }
          $calc = $basePct + $growth
          if ($calc -gt 98) { $calc = 98 }
          if ($calc -lt $lastPct) { $calc = $lastPct }
          $lastPct = $calc
          $pct = $calc
          $raw = ''
          if ($outLines.Count -gt 0) { $raw = $outLines[$outLines.Count - 1] }
          if (-not $raw -and $errLines.Count -gt 0) { $raw = $errLines[$errLines.Count - 1] }
          $detail = Format-UiDetail $raw
          if (-not $detail) { $detail = 'Preparing installer' }
        } else {
          $stages = @('Start', 'Run', 'Finish')
          if ($outLines.Count -gt 0 -or $errLines.Count -gt 0 -or $elapsed -ge 1) {
            $stageIndex = 1
          }
          $pct = -1
          $raw = ''
          if ($outLines.Count -gt 0) { $raw = $outLines[$outLines.Count - 1] }
          if (-not $raw -and $errLines.Count -gt 0) { $raw = $errLines[$errLines.Count - 1] }
          $detail = Format-UiDetail $raw
          if (-not $detail) { $detail = 'Working' }
        }
        $msg = $Label
        if ($elapsed -ge 1) { $msg += "  ($($elapsed)s)" }
        if ($detail) { $msg += "  -  $detail" }
        Write-UiSpinner -Frame $frames[$tick % 4] -Message $msg -Title $Label -Elapsed $elapsed -Percent $pct -Tick $tick -Stages $stages -StageIndex $stageIndex -Detail $detail -AllowCancel:$AllowCancel
      }
      $tick++
      Start-Sleep -Milliseconds 100
    }

    if ($cancelled -or $timedOut) {
      Stop-ProcessTree $proc
      $drainEnd = (Get-Date).AddSeconds(2)
      while ((($outTask) -or ($errTask)) -and ((Get-Date) -lt $drainEnd)) {
        $progressed = $false
        while ($outTask -and $outTask.IsCompleted) {
          $line = $null
          try { $line = $outTask.Result } catch { $line = $null }
          if ($null -eq $line) { $outTask = $null; break }
          [void]$outLines.Add([string]$line)
          try { $outTask = $proc.StandardOutput.ReadLineAsync() } catch { $outTask = $null; break }
          $progressed = $true
        }
        while ($errTask -and $errTask.IsCompleted) {
          $line = $null
          try { $line = $errTask.Result } catch { $line = $null }
          if ($null -eq $line) { $errTask = $null; break }
          [void]$errLines.Add([string]$line)
          try { $errTask = $proc.StandardError.ReadLineAsync() } catch { $errTask = $null; break }
          $progressed = $true
        }
        if (-not $progressed) { Start-Sleep -Milliseconds 25 }
      }
    } else {
      try { [void]$proc.WaitForExit(3000) } catch {}
      try { $proc.Refresh(); $exitCode = [int]$proc.ExitCode } catch { $exitCode = -1 }
    }
    Clear-UiSpinner
    return @{
      ExitCode = $exitCode
      StdOut = [string[]]$outLines.ToArray()
      StdErr = [string[]]$errLines.ToArray()
      Cancelled = [bool]$cancelled
      TimedOut = [bool]$timedOut
    }
  } catch {
    Clear-UiSpinner
    return @{
      ExitCode = -1
      StdOut = [string[]]@()
      StdErr = [string[]]@($_.Exception.Message)
      Cancelled = $false
      TimedOut = $false
    }
  } finally {
    Clear-UiSpinner
    if ($proc) {
      try { if (-not $proc.HasExited) { Stop-ProcessTree $proc } } catch {}
      try { $proc.Dispose() } catch {}
    }
  }
}

function Show-UpgradeHeader([string]$RemoteSha, [string]$Branch) {
  Write-Host ''
  Write-UiBoxTop
  Write-UiBoxTitle 'UPGRADING TWISTCLIP' 'Cyan'
  Write-UiBoxBottom
  Write-Field 'Target' ("build {0}  ({1})" -f (Get-ShortSha $RemoteSha), $Branch) 'White'
  Write-Field 'Note' 'keep this window open while it upgrades' 'DarkGray'
  Write-Host ''
}

function Get-UiRemoteSize([string]$Url) {
  $total = [long]0
  if (-not $script:UiCanAnimate -or -not $Url) { return $total }
  try {
    $head = Invoke-WebRequest -Uri $Url -Method Head -UseBasicParsing -TimeoutSec 10 -ErrorAction Stop
    $lenHeader = [string]$head.Headers['Content-Length']
    if ($lenHeader) { [void][long]::TryParse($lenHeader, [ref]$total) }
  } catch {}
  return $total
}

function Invoke-UiDownload {
  param(
    [string]$Url,
    [string]$OutFile,
    [string]$Label = 'Downloading',
    [int]$TimeoutSec = 0,
    [long]$MinBytes = 0
  )
  $curl = Get-Command 'curl.exe' -ErrorAction SilentlyContinue
  if (-not $curl -or -not $curl.Source) { return $false }
  try {
    if (Test-Path -LiteralPath $OutFile) { Remove-Item -LiteralPath $OutFile -Force -ErrorAction SilentlyContinue }
  } catch {}
  $total = Get-UiRemoteSize $Url
  $curlArgs = @('-L', '--fail', '--retry', '2', '--silent', '--show-error')
  if ($TimeoutSec -gt 0) { $curlArgs += @('--max-time', "$TimeoutSec") }
  $curlArgs += @('-o', $OutFile, $Url)
  $res = Invoke-UiProcess -FilePath $curl.Source -Arguments (Join-Args $curlArgs) -WorkingDirectory $Root -Label $Label -DetailMode 'size' -SizeFile $OutFile -TotalBytes $total
  if ($res.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $OutFile -PathType Leaf)) { return $false }
  if ($MinBytes -gt 0 -and (Get-Item -LiteralPath $OutFile).Length -lt $MinBytes) { return $false }
  return $true
}

function Get-PythonVersion([string]$Exe) {
  if (-not $Exe -or -not (Test-Path -LiteralPath $Exe -PathType Leaf)) { return '' }
  try {
    $out = & $Exe -c "import sys; print('%d.%d.%d' % sys.version_info[:3])" 2>$null
    if ($LASTEXITCODE -eq 0 -and $out) {
      $line = ($out | Select-Object -First 1)
      if ($line) { return $line.ToString().Trim() }
    }
  } catch {}
  return ''
}

function Get-FfmpegVersion([string]$Dir) {
  if (-not $Dir) { return '' }
  $exe = Join-Path $Dir 'ffmpeg.exe'
  if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { return '' }
  $r = Invoke-CaptureProcess -FilePath $exe -Arguments '-version' -TimeoutMs 5000
  if ($r.ExitCode -eq 0) {
    $first = ($r.StdOut -split "`r?`n" | Select-Object -First 1)
    if ($first -and $first -match 'ffmpeg version\s+(\S+)') { return $Matches[1] }
  }
  return ''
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

function Show-Banner {
  $version = Get-AppVersion
  $build = 'dev'
  try {
    $sha = Get-LocalSha
    if ($sha) { $build = Get-ShortSha $sha }
  } catch {}

  if ($script:UiPro) {
    Set-ProFont
    Write-Host ''
    Write-ProLogo
    Write-Host ''
    Write-Host ('   ' + $script:UiEsc + '[48;2;245;245;247m' + $script:UiEsc + '[38;2;17;18;20m PRO ' + $script:UiEsc + '[0m') -NoNewline
    Write-Ui '  Long videos in. Captioned short clips out.' 'White' -NoNewline
    Write-Ui (("v{0} {1} {2}" -f $version, [string][char]0x00B7, $build).PadLeft(20)) 'DarkGray'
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
  Write-Host ("  TWISTCLIP PRO   v{0}   build {1}" -f $version, $build) -ForegroundColor White
  Write-Host '  Long video -> captioned short clips' -ForegroundColor DarkGray
  Write-Host '  Clips | Captions | Faceless Studio | Custom Music' -ForegroundColor DarkGray
  Write-Host ''
  Write-Rule
  Write-Field 'Folder' $Root
  Write-Field 'Data' (Get-DataDir) 'Gray'
  Write-Rule
  Write-Host ''
}

# --------------------------------------------------------------------------- #
# Ports and existing instance
# --------------------------------------------------------------------------- #

function Test-TwistClipAt([int]$p) {
  $resp = $null
  try {
    $req = [System.Net.HttpWebRequest]::Create("http://127.0.0.1:${p}/api/v1/faceless/catalog")
    $req.Method = 'GET'
    $req.Timeout = 2000
    $req.ReadWriteTimeout = 2000
    $req.Proxy = $null
    $resp = $req.GetResponse()
    $reader = New-Object System.IO.StreamReader($resp.GetResponseStream())
    try { $body = $reader.ReadToEnd() } finally { $reader.Close() }
    return ($body -match '"caption_styles"' -and $body -match '"steps"')
  } catch {
    return $false
  } finally {
    if ($resp) { try { $resp.Close() } catch {} }
  }
}

function Test-PortFree([int]$p) {
  $listener = $null
  try {
    $listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $p)
    $listener.Start()
    $listener.Stop()
    return $true
  } catch {
    if ($listener) { try { $listener.Stop() } catch {} }
    return $false
  }
}

function Open-Browser([string]$Url) {
  try {
    Start-Process $Url | Out-Null
    return $true
  } catch {
    Warn "Could not open the browser automatically. Open this address yourself: $Url"
    return $false
  }
}

# --------------------------------------------------------------------------- #
# Python
# --------------------------------------------------------------------------- #

function Test-PythonOk([string]$exe) {
  if (-not $exe) { return $false }
  if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { return $false }
  try {
    $out = & $exe -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($LASTEXITCODE -ne 0) { return $false }
    $line = $out | Select-Object -First 1
    if (-not $line) { return $false }
    $ver = [version]($line.ToString().Trim())
    return ($ver -ge [version]'3.11')
  } catch {
    return $false
  }
}

function Find-SystemPython {
  $found = New-Object System.Collections.Generic.List[string]
  $py = Get-Command 'py.exe' -ErrorAction SilentlyContinue
  if ($py -and $py.Source) {
    foreach ($tag in @('-3.12', '-3.11', '-3.13', '-3.14', '-3')) {
      try {
        $out = & $py.Source $tag -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) {
          $line = ($out | Select-Object -First 1)
          if ($line) { $found.Add($line.ToString().Trim()) }
        }
      } catch {}
    }
  }
  foreach ($name in @('python.exe', 'python3.exe')) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -and $cmd.Source -notmatch 'WindowsApps') {
      $found.Add($cmd.Source)
    }
  }
  if ($env:LOCALAPPDATA) {
    foreach ($ver in @('Python312', 'Python311', 'Python313', 'Python314')) {
      $p = Join-Path $env:LOCALAPPDATA "Programs\Python\$ver\python.exe"
      if (Test-Path -LiteralPath $p -PathType Leaf) { $found.Add($p) }
    }
  }
  foreach ($p in @(
    'C:\Python313\python.exe',
    'C:\Python312\python.exe',
    'C:\Python311\python.exe',
    'C:\Program Files\Python313\python.exe',
    'C:\Program Files\Python312\python.exe'
  )) {
    if (Test-Path -LiteralPath $p -PathType Leaf) { $found.Add($p) }
  }
  foreach ($candidate in ($found | Select-Object -Unique)) {
    if (Test-PythonOk $candidate) { return $candidate }
  }
  return $null
}

# TwistClip-Setup.exe installs a copy that has its own Python and ffmpeg in the
# runtime folder, and leaves this marker file next to it.
function Test-Installed {
  return (Test-Path -LiteralPath (Join-Path $Root '.twistclip-installed') -PathType Leaf)
}

# "Uninstall TwistClip" in the Start menu, for copies installed before the setup made it.
# Made once: a person who deletes it does not get it back.
function Add-UninstallLink {
  $list = Join-Path $Root '.twistclip-installed'
  $exe = Join-Path $Root 'TwistClip.exe'
  if (-not (Test-Installed) -or -not (Test-Path -LiteralPath $exe -PathType Leaf)) { return }
  try {
    $menu = @([IO.File]::ReadAllLines($list) | Where-Object { $_ -like 'menu=*' } | ForEach-Object { $_.Substring(5) })
    if ($menu.Count -ne 1) { return }
    $file = Join-Path (Split-Path -Parent $menu[0]) 'Uninstall TwistClip.lnk'
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($file)
    $link.TargetPath = $exe
    $link.Arguments = '/uninstall'
    $link.WorkingDirectory = $Root
    $link.Description = 'Take TwistClip off this computer'
    $link.Save()
    # Uninstalling deletes the icons on this list.
    [IO.File]::AppendAllText($list, "menu=$file`r`n", (New-Object Text.UTF8Encoding($false)))
  } catch {}
}

function Get-BuiltInPython {
  $exe = Join-Path $Root 'runtime\python\python.exe'
  if (Test-PythonOk $exe) { return $exe }
  return $null
}

function Install-Python {
  $arch = $env:PROCESSOR_ARCHITECTURE
  if ($env:PROCESSOR_ARCHITEW6432) { $arch = $env:PROCESSOR_ARCHITEW6432 }
  $suffix = 'amd64'
  if ($arch -eq 'ARM64') { $suffix = 'arm64' }
  $ver = '3.12.8'
  $name = "python-$ver-$suffix.exe"
  $url = "https://www.python.org/ftp/python/$ver/$name"
  $dest = Join-Path $env:TEMP "twistclip-$name"

  Step "Installing Python $ver (one time, no admin needed)"
  $downloaded = $false
  $downloaded = Invoke-UiDownload -Url $url -OutFile $dest -Label "Downloading Python $ver (one time)" -TimeoutSec 900
  if (-not $downloaded) {
    try { Remove-Item -LiteralPath $dest -Force -ErrorAction SilentlyContinue } catch {}
    Say "    Downloading $url"
    try {
      Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing -TimeoutSec 900
      $downloaded = (Test-Path -LiteralPath $dest -PathType Leaf)
    } catch {
      Warn "Download failed: $($_.Exception.Message)"
    }
  }
  if (-not $downloaded) {
    Fail "Could not download Python. Check the internet connection, then run the launcher again."
    return $false
  }
  Ok ("Downloaded Python installer ({0})" -f (Format-UiSize (Get-Item -LiteralPath $dest).Length))

  try {
    $sig = Get-AuthenticodeSignature -LiteralPath $dest
    if ($sig.Status -ne 'Valid') {
      Remove-Item -LiteralPath $dest -Force -ErrorAction SilentlyContinue
      Fail "The Python installer could not be verified (signature: $($sig.Status)). Download stopped."
      return $false
    }
  } catch {
    Warn "Could not check the Python installer signature; continuing."
  }

  $arguments = '/quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_test=0 Include_doc=0 Shortcuts=0'
  $installCode = -1
  try {
    $res = Invoke-UiProcess -FilePath $dest -Arguments $arguments -WorkingDirectory $Root -Label 'Running the Python installer (silent, one time)'
    $installCode = [int]$res.ExitCode
  } catch {
    Fail "The Python installer could not start: $($_.Exception.Message)"
    return $false
  } finally {
    Remove-Item -LiteralPath $dest -Force -ErrorAction SilentlyContinue
  }
  if ($installCode -ne 0 -and $installCode -ne 3010) {
    Fail "The Python installer exited with code $installCode."
    return $false
  }
  Ok "Python $ver installed"
  return $true
}

function Test-PythonDeps([string]$exe) {
  try {
    & $exe -c "import fastapi, uvicorn, pydantic, multipart, yt_dlp" 2>$null
    return ($LASTEXITCODE -eq 0)
  } catch {
    return $false
  }
}

# --------------------------------------------------------------------------- #
# ffmpeg
# --------------------------------------------------------------------------- #

function Test-FfmpegDir([string]$dir) {
  if (-not $dir) { return $false }
  return ((Test-Path -LiteralPath (Join-Path $dir 'ffmpeg.exe') -PathType Leaf) -and
          (Test-Path -LiteralPath (Join-Path $dir 'ffprobe.exe') -PathType Leaf))
}

function Find-FfmpegDir {
  $dirs = New-Object System.Collections.Generic.List[string]
  if ($env:TWISTCLIP_FFMPEG) {
    $d = Split-Path -Parent $env:TWISTCLIP_FFMPEG
    if ($d) { $dirs.Add($d) }
  }
  $dirs.Add((Join-Path $Root 'runtime\ffmpeg\bin'))
  $cmd = Get-Command 'ffmpeg.exe' -ErrorAction SilentlyContinue
  if ($cmd -and $cmd.Source) { $dirs.Add((Split-Path -Parent $cmd.Source)) }

  $roots = New-Object System.Collections.Generic.List[string]
  if ($env:LOCALAPPDATA) {
    $roots.Add((Join-Path $env:LOCALAPPDATA 'Programs\ffmpeg'))
    $roots.Add((Join-Path $env:LOCALAPPDATA 'TwistClip\ffmpeg'))
    $roots.Add((Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links'))
  }
  $roots.Add('C:\ffmpeg\bin')
  $roots.Add('C:\Program Files\ffmpeg\bin')
  $roots.Add((Join-Path $Root 'tools\ffmpeg\bin'))
  $roots.Add((Join-Path $Root 'tools\ffmpeg'))

  foreach ($r in $roots) {
    if (-not (Test-Path -LiteralPath $r -PathType Container)) { continue }
    $dirs.Add($r)
    try {
      foreach ($sub in (Get-ChildItem -LiteralPath $r -Directory -ErrorAction SilentlyContinue)) {
        $dirs.Add($sub.FullName)
        $bin = Join-Path $sub.FullName 'bin'
        if (Test-Path -LiteralPath $bin -PathType Container) { $dirs.Add($bin) }
      }
    } catch {}
  }
  foreach ($d in ($dirs | Select-Object -Unique)) {
    if (Test-FfmpegDir $d) { return $d }
  }
  return $null
}

# Find the SHA-256 for one file in the text a download site publishes. The text
# is either only the hash, or lines of "hash  filename".
function Find-PublishedHash([string]$Text, [string]$FileName) {
  foreach ($line in ($Text -split "`r?`n")) {
    if ($line -match '^\s*([0-9A-Fa-f]{64})\s*$') { return $Matches[1].ToLowerInvariant() }
    if ($line -match '^\s*([0-9A-Fa-f]{64})\s+\*?(\S+)\s*$' -and $Matches[2] -eq $FileName) {
      return $Matches[1].ToLowerInvariant()
    }
  }
  return ''
}

function Get-FileSha256([string]$Path) {
  $sha = [System.Security.Cryptography.SHA256]::Create()
  $stream = [System.IO.File]::OpenRead($Path)
  try { return ([BitConverter]::ToString($sha.ComputeHash($stream)) -replace '-', '').ToLowerInvariant() }
  finally { $stream.Dispose(); $sha.Dispose() }
}

# True only when the file is exactly the one the download site published.
function Test-PublishedDownload([string]$Path, [string]$HashUrl, [string]$FileName) {
  try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $content = (Invoke-WebRequest -Uri $HashUrl -UseBasicParsing -TimeoutSec 60).Content
    if ($content -is [byte[]]) { $content = [Text.Encoding]::ASCII.GetString($content) }
    $expected = Find-PublishedHash $content $FileName
  } catch { $expected = '' }
  if (-not $expected) {
    Warn "Could not get the safety code for this ffmpeg download, so it was not used."
    return $false
  }
  if ((Get-FileSha256 $Path) -ne $expected) {
    Warn "This ffmpeg download does not match the published file, so it was not used."
    return $false
  }
  return $true
}

function Install-Ffmpeg {
  $urls = @(
    'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip',
    'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip'
  )
  $hashUrls = @(
    'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip.sha256',
    'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/checksums.sha256'
  )
  $stamp = [Guid]::NewGuid().ToString('N').Substring(0, 8)
  $tmp = Join-Path $env:TEMP "twistclip-ffmpeg-$stamp"
  New-Item -ItemType Directory -Path $tmp -Force | Out-Null
  $zip = Join-Path $tmp 'ffmpeg.zip'

  Step "Installing ffmpeg (one time, about 120 MB download)"
  $downloaded = $false
  $curl = Get-Command 'curl.exe' -ErrorAction SilentlyContinue
  $mirror = 0
  foreach ($url in $urls) {
    $mirror++
    $got = $false
    try {
      if ($curl -and $curl.Source) {
        if (Invoke-UiDownload -Url $url -OutFile $zip -Label "Downloading ffmpeg (mirror $mirror of $($urls.Count))" -TimeoutSec 900 -MinBytes 5000000) {
          $got = $true
        } else {
          Warn "Download failed from this mirror."
        }
      } else {
        Say "    Downloading $url"
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing -TimeoutSec 900
        if ((Test-Path -LiteralPath $zip -PathType Leaf) -and ((Get-Item -LiteralPath $zip).Length -gt 5000000)) {
          $got = $true
        }
      }
      if ($got -and (Test-PublishedDownload $zip $hashUrls[$mirror - 1] ($url -split '/')[-1])) {
        $downloaded = $true
        break
      }
    } catch {
      Warn "Download failed from this mirror: $($_.Exception.Message)"
    }
    Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
  }
  if (-not $downloaded) {
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    Fail "Could not download a safe copy of ffmpeg. Check the internet connection, then run the launcher again."
    return $null
  }
  Ok ("Downloaded ffmpeg ({0})" -f (Format-UiSize (Get-Item -LiteralPath $zip).Length))

  Say "    Unpacking ffmpeg..."
  $extract = Join-Path $tmp 'extract'
  $unpacked = $false
  try {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($zip, $extract)
    $unpacked = $true
  } catch {}
  if (-not $unpacked) {
    try {
      Expand-Archive -LiteralPath $zip -DestinationPath $extract -Force
      $unpacked = $true
    } catch {
      Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
      Fail "Could not unpack the ffmpeg download: $($_.Exception.Message)"
      return $null
    }
  }

  $ff = Get-ChildItem -LiteralPath $extract -Recurse -Filter 'ffmpeg.exe' -File -ErrorAction SilentlyContinue | Select-Object -First 1
  $fp = Get-ChildItem -LiteralPath $extract -Recurse -Filter 'ffprobe.exe' -File -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $ff -or -not $fp) {
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    Fail "The ffmpeg download did not contain ffmpeg.exe and ffprobe.exe."
    return $null
  }

  $targetDir = Join-Path $env:LOCALAPPDATA 'Programs\ffmpeg\bin'
  New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
  Copy-Item -LiteralPath $ff.FullName -Destination (Join-Path $targetDir 'ffmpeg.exe') -Force
  Copy-Item -LiteralPath $fp.FullName -Destination (Join-Path $targetDir 'ffprobe.exe') -Force
  Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
  if (Test-FfmpegDir $targetDir) {
    Ok "ffmpeg installed to $targetDir"
    return $targetDir
  }
  Fail "ffmpeg was downloaded but could not be copied to $targetDir."
  return $null
}

# --------------------------------------------------------------------------- #
# Automatic updates
# --------------------------------------------------------------------------- #

function Get-GitPath {
  $cmd = Get-Command 'git.exe' -ErrorAction SilentlyContinue
  if (-not $cmd) { $cmd = Get-Command 'git' -ErrorAction SilentlyContinue }
  if ($cmd -and $cmd.Source) { return $cmd.Source }
  $fallback = 'C:\Program Files\Git\cmd\git.exe'
  if (Test-Path -LiteralPath $fallback -PathType Leaf) { return $fallback }
  return $null
}

function Get-ShortSha([string]$Sha) {
  if (-not $Sha) { return '' }
  if ($Sha.Length -gt 7) { return $Sha.Substring(0, 7) }
  return $Sha
}

function Join-Args([string[]]$Items) {
  $parts = @()
  foreach ($item in $Items) {
    if ($null -eq $item) { $parts += '""'; continue }
    $value = [string]$item
    if ($value.Length -eq 0 -or $value -match '[\s"]') {
      $parts += '"' + ($value -replace '"', '\"') + '"'
    } else {
      $parts += $value
    }
  }
  return ($parts -join ' ')
}

function Invoke-CaptureProcess {
  param(
    [string]$FilePath,
    [string]$Arguments = '',
    [int]$TimeoutMs = 15000,
    [string]$WorkingDirectory = ''
  )
  $proc = $null
  try {
    $si = New-Object System.Diagnostics.ProcessStartInfo
    $si.FileName = $FilePath
    $si.Arguments = $Arguments
    $si.UseShellExecute = $false
    $si.CreateNoWindow = $true
    $si.RedirectStandardOutput = $true
    $si.RedirectStandardError = $true
    if ($WorkingDirectory) { $si.WorkingDirectory = $WorkingDirectory }
    $si.EnvironmentVariables['GIT_TERMINAL_PROMPT'] = '0'
    $si.EnvironmentVariables['GCM_INTERACTIVE'] = 'never'
    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $si
    if (-not $proc.Start()) {
      return @{ ExitCode = -1; StdOut = ''; StdErr = 'could not start process'; TimedOut = $false }
    }
    $outTask = $proc.StandardOutput.ReadToEndAsync()
    $errTask = $proc.StandardError.ReadToEndAsync()
    if (-not $proc.WaitForExit($TimeoutMs)) {
      try { $proc.Kill() } catch {}
      return @{ ExitCode = -1; StdOut = ''; StdErr = 'timed out'; TimedOut = $true }
    }
    try { $proc.WaitForExit() } catch {}
    $stdout = ''
    $stderr = ''
    try { $stdout = [string]$outTask.Result } catch {}
    try { $stderr = [string]$errTask.Result } catch {}
    return @{ ExitCode = $proc.ExitCode; StdOut = $stdout; StdErr = $stderr; TimedOut = $false }
  } catch {
    return @{ ExitCode = -1; StdOut = ''; StdErr = $_.Exception.Message; TimedOut = $false }
  } finally {
    if ($proc) { try { $proc.Dispose() } catch {} }
  }
}

function Get-UpdateSource {
  $repoUrl = 'https://github.com/twist-hero/TwistClip.git'
  $branch = 'main'
  $file = Join-Path $Root 'scripts\update-source.json'
  if (Test-Path -LiteralPath $file -PathType Leaf) {
    try {
      $cfg = Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
      if ($cfg.repo) { $repoUrl = [string]$cfg.repo }
      if ($cfg.branch) { $branch = [string]$cfg.branch }
    } catch {}
  }
  if ($env:TWISTCLIP_UPDATE_REPO) { $repoUrl = $env:TWISTCLIP_UPDATE_REPO }
  if ($env:TWISTCLIP_UPDATE_BRANCH) { $branch = $env:TWISTCLIP_UPDATE_BRANCH }
  return @{ Repo = $repoUrl.Trim(); Branch = $branch.Trim() }
}

function Get-GitHubRepoInfo([string]$RepoUrl) {
  if (-not $RepoUrl) { return $null }
  $m = [regex]::Match($RepoUrl, 'github\.com[/:]([^/]+)/([^/]+?)(?:\.git)?/?$')
  if ($m.Success) {
    return @{ Owner = $m.Groups[1].Value; Name = $m.Groups[2].Value }
  }
  return $null
}

function Get-RemoteShaViaGit([string]$GitExe, [string]$RepoUrl, [string]$Branch) {
  $line = Join-Args @('ls-remote', '--heads', $RepoUrl, "refs/heads/$Branch")
  $r = Invoke-UiProcess -FilePath $GitExe -Arguments $line -Label 'Checking GitHub for updates' -TimeoutSec 15
  if ($r.ExitCode -eq 0) {
    $text = [string]($r.StdOut -join "`n")
    $m = [regex]::Match($text, '(?m)^([0-9a-f]{40})\s+refs/heads/')
    if ($m.Success) { return $m.Groups[1].Value }
  }
  return $null
}

function Get-RemoteShaViaApi([string]$RepoUrl, [string]$Branch) {
  $info = Get-GitHubRepoInfo $RepoUrl
  if (-not $info) { return $null }
  try {
    $uri = "https://api.github.com/repos/$($info.Owner)/$($info.Name)/commits/$Branch"
    $resp = Invoke-RestMethod -Uri $uri -UserAgent 'TwistClip' -TimeoutSec 10 -ErrorAction Stop
    if ($resp -and $resp.sha -and ([string]$resp.sha -match '^[0-9a-f]{40}$')) {
      return [string]$resp.sha
    }
  } catch {}
  # Public repos also expose the commit list as an Atom feed (no API rate limit).
  try {
    $feed = "https://github.com/$($info.Owner)/$($info.Name)/commits/$Branch.atom"
    $resp = Invoke-WebRequest -Uri $feed -UseBasicParsing -UserAgent 'TwistClip' -TimeoutSec 10 -ErrorAction Stop
    $m = [regex]::Match([string]$resp.Content, 'Commit/([0-9a-f]{40})')
    if ($m.Success) { return $m.Groups[1].Value }
  } catch {}
  return $null
}

function Get-RemoteSha {
  param([hashtable]$Source)
  $gitExe = Get-GitPath
  if ($gitExe) {
    # git ls-remote works for public repos without a login and is fresher than the
    # GitHub API cache right after a push.
    $sha = Get-RemoteShaViaGit $gitExe $Source.Repo $Source.Branch
    if ($sha) { return $sha }
  }
  $sha = Get-RemoteShaViaApi $Source.Repo $Source.Branch
  if ($sha) { return $sha }
  return $null
}

function Get-LocalSha {
  $gitExe = Get-GitPath
  if ($gitExe -and (Test-Path -LiteralPath (Join-Path $Root '.git'))) {
    $r = Invoke-CaptureProcess -FilePath $gitExe -Arguments 'rev-parse HEAD' -TimeoutMs 8000 -WorkingDirectory $Root
    if ($r.ExitCode -eq 0) {
      $line = ($r.StdOut -split "`r?`n" | Select-Object -First 1)
      if ($line -and $line.Trim() -match '^[0-9a-f]{40}$') { return $line.Trim() }
    }
  }
  $stampFile = Join-Path $Root '.twistclip-version'
  if (Test-Path -LiteralPath $stampFile -PathType Leaf) {
    try {
      $line = (Get-Content -LiteralPath $stampFile -ErrorAction Stop | Select-Object -First 1)
      if ($line -and $line.Trim() -match '^[0-9a-f]{40}$') { return $line.Trim() }
    } catch {}
  }
  return $null
}

function Set-LocalStamp([string]$Sha) {
  if ($Sha -match '^[0-9a-f]{40}$') {
    try {
      Set-Content -LiteralPath (Join-Path $Root '.twistclip-version') -Value $Sha -Encoding ASCII
    } catch {}
  }
}

function Test-RemoteIsNewer([string]$RemoteSha) {
  $localSha = Get-LocalSha
  if (-not $localSha) { return $true }
  if ($localSha -eq $RemoteSha) { return $false }
  $gitExe = Get-GitPath
  if ($gitExe -and (Test-Path -LiteralPath (Join-Path $Root '.git'))) {
    $line = Join-Args @('merge-base', '--is-ancestor', $RemoteSha, 'HEAD')
    $r = Invoke-CaptureProcess -FilePath $gitExe -Arguments $line -TimeoutMs 15000 -WorkingDirectory $Root
    # Exit 0 means this clone already contains the remote commit (local is ahead).
    if ($r.ExitCode -eq 0) { return $false }
  }
  return $true
}

function Copy-TreeOverlay([string]$SourceDir, [string]$DestDir) {
  if (-not (Test-Path -LiteralPath $DestDir)) {
    New-Item -ItemType Directory -Path $DestDir -Force | Out-Null
  }
  foreach ($item in (Get-ChildItem -LiteralPath $SourceDir -Force)) {
    $target = Join-Path $DestDir $item.Name
    if ($item.PSIsContainer) {
      Copy-TreeOverlay $item.FullName $target
    } else {
      Copy-Item -LiteralPath $item.FullName -Destination $target -Force
    }
  }
}

function Update-TwistClipViaZip {
  param([hashtable]$Source, [string]$RemoteSha)
  $info = Get-GitHubRepoInfo $Source.Repo
  $archiveUrl = $env:TWISTCLIP_UPDATE_ARCHIVE_URL
  if (-not $info -and -not $archiveUrl) {
    Warn "Automatic update needs a GitHub repository address; starting the current version."
    return $false
  }
  $stamp = [Guid]::NewGuid().ToString('N').Substring(0, 8)
  $tmp = Join-Path $env:TEMP "twistclip-update-$stamp"
  $zipFile = Join-Path $tmp 'update.zip'
  $extract = Join-Path $tmp 'extract'
  $newApps = Join-Path $Root 'apps.twistclip-new'
  $oldApps = Join-Path $Root 'apps.twistclip-old'
  $newPkg = Join-Path $Root 'twistclip.twistclip-new'
  $oldPkg = Join-Path $Root 'twistclip.twistclip-old'
  $swapped = $false
  try {
    New-Item -ItemType Directory -Path $tmp -Force | Out-Null
    $shortSha = Get-ShortSha $RemoteSha
    $downloadLabel = "Downloading update (build $shortSha)"
    if ($archiveUrl) {
      $url = $archiveUrl
    } else {
      $url = "https://codeload.github.com/$($info.Owner)/$($info.Name)/zip/refs/heads/$($Source.Branch)"
    }
    $downloaded = $false
    $downloaded = Invoke-UiDownload -Url $url -OutFile $zipFile -Label $downloadLabel -TimeoutSec 180
    if (-not $downloaded) {
      try {
        Step "Downloading update with Windows fallback"
        Invoke-WebRequest -Uri $url -OutFile $zipFile -UseBasicParsing -TimeoutSec 180 -ErrorAction Stop
        $downloaded = (Test-Path -LiteralPath $zipFile -PathType Leaf)
      } catch {}
    }
    if (-not $downloaded -or (Get-Item -LiteralPath $zipFile).Length -lt 1000) {
      Warn "Could not download the update (the GitHub repo may be private). Starting the current version."
      return $false
    }
    Ok ("Downloaded update archive ({0})" -f (Format-UiSize (Get-Item -LiteralPath $zipFile).Length))

    Step "Unpacking update files"
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($zipFile, $extract)
    $srcRoot = $null
    foreach ($dir in (Get-ChildItem -LiteralPath $extract -Directory)) {
      if (Test-Path -LiteralPath (Join-Path $dir.FullName 'pyproject.toml') -PathType Leaf) {
        $srcRoot = $dir.FullName
        break
      }
    }
    if (-not $srcRoot -or
        -not (Test-Path -LiteralPath (Join-Path $srcRoot 'apps\api\main.py') -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $srcRoot 'twistclip\cli.py') -PathType Leaf)) {
      Warn "The downloaded update did not look like TwistClip. Starting the current version."
      return $false
    }
    Ok "Update package verified"

    # Remove leftovers from an interrupted earlier update.
    foreach ($p in @($newApps, $oldApps, $newPkg, $oldPkg)) {
      if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue }
    }

    # Stage the new code next to the old code first, so a failed copy can be undone.
    Copy-Item -LiteralPath (Join-Path $srcRoot 'apps') -Destination $newApps -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $srcRoot 'twistclip') -Destination $newPkg -Recurse -Force
    if (-not (Test-Path -LiteralPath (Join-Path $newApps 'api\main.py') -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $newPkg 'cli.py') -PathType Leaf)) {
      Warn "The update was incomplete. Starting the current version."
      return $false
    }

    Step "Installing the new version"
    $movedApps = $false
    $movedPkg = $false
    try {
      if (Test-Path -LiteralPath (Join-Path $Root 'apps')) {
        Move-Item -LiteralPath (Join-Path $Root 'apps') -Destination $oldApps
        $movedApps = $true
      }
      Move-Item -LiteralPath $newApps -Destination (Join-Path $Root 'apps')

      if (Test-Path -LiteralPath (Join-Path $Root 'twistclip')) {
        Move-Item -LiteralPath (Join-Path $Root 'twistclip') -Destination $oldPkg
        $movedPkg = $true
      }
      Move-Item -LiteralPath $newPkg -Destination (Join-Path $Root 'twistclip')
      $swapped = $true
    } catch {
      # Put the previous code back if the swap failed halfway.
      try { if (Test-Path -LiteralPath (Join-Path $Root 'apps')) { Remove-Item -LiteralPath (Join-Path $Root 'apps') -Recurse -Force } } catch {}
      try { if ($movedApps -and (Test-Path -LiteralPath $oldApps)) { Move-Item -LiteralPath $oldApps -Destination (Join-Path $Root 'apps') } } catch {}
      try { if (Test-Path -LiteralPath (Join-Path $Root 'twistclip')) { Remove-Item -LiteralPath (Join-Path $Root 'twistclip') -Recurse -Force } } catch {}
      try { if ($movedPkg -and (Test-Path -LiteralPath $oldPkg)) { Move-Item -LiteralPath $oldPkg -Destination (Join-Path $Root 'twistclip') } } catch {}
      throw
    }

    # Copy the rest (top-level files, scripts, tools, ...) over the current install.
    # Skip developer files that are not part of the shared app.
    $skipNames = @('tests', 'docs', 'desktop', 'setup', 'reports', 'research', '.github', '.git')
    # An installed copy is opened with TwistClip.exe and does not need these.
    if (Test-Installed) { $skipNames += @('Start-TwistClip.bat', 'Make-Share-Zip.bat', 'HOW-TO-INSTALL-TWISTCLIP.txt', '.gitignore') }
    foreach ($item in (Get-ChildItem -LiteralPath $srcRoot -Force)) {
      if ($item.Name -eq 'apps' -or $item.Name -eq 'twistclip') { continue }
      if ($skipNames -contains $item.Name) { continue }
      if (-not $item.PSIsContainer) {
        if ($item.Name -match '^_') { continue }
        if ($item.Name -eq 'MYFACELESSAI_DASHBOARD_ANALYSIS.md') { continue }
        if ($item.Name -eq 'rea-dashboard.evidence.json') { continue }
      }
      $target = Join-Path $Root $item.Name
      if ((Test-Installed) -and -not (Test-Path -LiteralPath $target)) {
        # Uninstalling removes only what is on this list.
        Add-Content -LiteralPath (Join-Path $Root '.twistclip-installed') -Value "item=$($item.Name)" -Encoding ASCII
      }
      if ($item.PSIsContainer) {
        Copy-TreeOverlay $item.FullName $target
      } else {
        Copy-Item -LiteralPath $item.FullName -Destination $target -Force
      }
    }

    foreach ($p in @($oldApps, $oldPkg)) {
      if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue }
    }
    Set-LocalStamp $RemoteSha
    Ok "Updated TwistClip to $(Get-ShortSha $RemoteSha)"
    return $true
  } catch {
    if ($swapped) {
      try { if (Test-Path -LiteralPath (Join-Path $Root 'apps')) { Remove-Item -LiteralPath (Join-Path $Root 'apps') -Recurse -Force } } catch {}
      try { if (Test-Path -LiteralPath $oldApps) { Move-Item -LiteralPath $oldApps -Destination (Join-Path $Root 'apps') } } catch {}
      try { if (Test-Path -LiteralPath (Join-Path $Root 'twistclip')) { Remove-Item -LiteralPath (Join-Path $Root 'twistclip') -Recurse -Force } } catch {}
      try { if (Test-Path -LiteralPath $oldPkg) { Move-Item -LiteralPath $oldPkg -Destination (Join-Path $Root 'twistclip') } } catch {}
    }
    Warn "Automatic update failed: $($_.Exception.Message). Starting the current version."
    return $false
  } finally {
    foreach ($p in @($newApps, $newPkg)) {
      if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue }
    }
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }
  }
}

function Update-TwistClip {
  param([switch]$Quiet, [switch]$Prompt)
  $source = Get-UpdateSource
  Show-Busy 'Checking for a new version'
  $remote = Get-RemoteSha $source
  Clear-Busy
  if (-not $remote) {
    if (-not $Quiet) {
      Warn "Update check skipped (could not reach GitHub). Starting the installed version."
    }
    return $false
  }
  $local = Get-LocalSha
  if ($local -eq $remote) {
    if (-not $Quiet) { Ok "TwistClip is up to date ($(Get-ShortSha $remote))" }
    return $false
  }
  if (-not (Test-RemoteIsNewer $remote)) {
    if (-not $Quiet) { Ok "TwistClip is up to date ($(Get-ShortSha $local))" }
    return $false
  }

  if ($Prompt) {
    $localLabel = 'unknown'
    if ($local) { $localLabel = 'build ' + (Get-ShortSha $local) }
    Write-Host ''
    Write-UiBoxTop 'Yellow'
    Write-UiBoxTitle 'UPDATE AVAILABLE' 'Yellow'
    Write-UiBoxBottom 'Yellow'
    Write-Field 'Installed' $localLabel 'Gray'
    Write-Field 'Available' ('build ' + (Get-ShortSha $remote) + '  (' + $source.Branch + ')') 'White'
    Write-Field 'Your data' 'projects, settings and keys stay untouched' 'DarkGray'
    Write-Host ''
    $answer = ''
    Write-Host -NoNewline '  Install the new version now? [Y/n] '
    try {
      $answer = Read-Host
    } catch {
      $answer = 'y'
    }
    $choice = ([string]$answer).Trim().ToLowerInvariant()
    if ($choice -and @('y', 'yes') -notcontains $choice) {
      Warn "Update skipped. Starting the current version."
      Say "    You can install it next time you open TWISTCLIP." 'DarkGray'
      return $false
    }
    Write-Host ''
  }

  Show-UpgradeHeader $remote $source.Branch

  $gitExe = Get-GitPath
  if ($gitExe -and (Test-Path -LiteralPath (Join-Path $Root '.git'))) {
    # A git clone: only update when there are no local code edits.
    $dirty = Invoke-CaptureProcess -FilePath $gitExe -Arguments 'status --porcelain --untracked-files=no' -TimeoutMs 15000 -WorkingDirectory $Root
    if ($dirty.ExitCode -ne 0 -or $dirty.StdOut.Trim().Length -gt 0) {
      Warn "This folder has local code changes; skipping the automatic update."
      return $false
    }
    $line = Join-Args @('pull', '--ff-only', 'origin', $source.Branch)
    $pull = Invoke-UiProcess -FilePath $gitExe -Arguments $line -WorkingDirectory $Root -Label "Pulling the latest changes from origin/$($source.Branch)" -TimeoutSec 180
    if ($pull.ExitCode -ne 0) {
      $detail = Get-UiLastLine -StdErr $pull.StdErr -StdOut $pull.StdOut
      if (-not $detail) { $detail = 'git pull failed' }
      Warn "Automatic update failed: $detail. Starting the current version."
      return $false
    }
    Set-LocalStamp $remote
    Ok "Updated TwistClip to $(Get-ShortSha $remote)"
    return $true
  }

  return (Update-TwistClipViaZip -Source $source -RemoteSha $remote)
}

function Show-UpdateNotice {
  try {
    $source = Get-UpdateSource
    $remote = Get-RemoteSha $source
    if ($remote -and (Test-RemoteIsNewer $remote)) {
      Write-Host ''
      Write-UiBoxTop 'Yellow'
      Write-UiBoxTitle 'UPDATE AVAILABLE' 'Yellow'
      Write-UiBoxBottom 'Yellow'
      Warn "A newer version of TwistClip is available. Close the running TwistClip window, then open TwistClip again to upgrade."
    }
  } catch {}
}

# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

function Invoke-Main {
  Show-Banner

  if ($UpdateOnly) {
    [void](Update-TwistClip -Prompt:$PromptUpdate)
    return 0
  }

  # ---- 1. pick a port, or reuse a copy that is already running ----------- #
  $basePort = 8080
  if ($Port -gt 0) {
    $basePort = $Port
  } elseif ($env:TWISTCLIP_PORT) {
    try { $basePort = [int]$env:TWISTCLIP_PORT } catch {}
  }

  $chosen = 0
  if ($Port -gt 0) {
    if (Test-TwistClipAt $Port) {
      $url = "http://localhost:$Port/"
      Ok "TwistClip is already running at $url"
      if (-not $SkipUpdate) { Show-UpdateNotice }
      if (-not $NoBrowser) { [void](Open-Browser $url) }
      return 0
    }
    if (-not (Test-PortFree $Port)) {
      Fatal "Port $Port is already used by another program. Close it, or start with a different -Port."
    }
    $chosen = $Port
  } else {
    foreach ($p in ($basePort..($basePort + 20))) {
      if (Test-TwistClipAt $p) {
        $url = "http://localhost:$p/"
        Ok "TwistClip is already running at $url"
        if (-not $SkipUpdate) { Show-UpdateNotice }
        if (-not $NoBrowser) { [void](Open-Browser $url) }
        return 0
      }
      if (Test-PortFree $p) { $chosen = $p; break }
    }
    if ($chosen -eq 0) {
      Fatal "No free port was found between $basePort and $($basePort + 20)."
    }
  }

  # ---- 2. check for updates (prompt before installing) -------------------- #
  if (-not $SkipUpdate) {
    [void](Update-TwistClip -Prompt:(-not (Test-Installed)))
  }

  # ---- 3. Python: reuse .venv, else find or install Python --------------- #
  $venvDir = Join-Path $Root '.venv'
  $venvPy = Join-Path $venvDir 'Scripts\python.exe'
  $pyLabel = ''
  Show-Busy 'Checking Python'
  $builtIn = Get-BuiltInPython
  if ($builtIn) {
    $venvPy = $builtIn
    $venvDir = Split-Path -Parent $builtIn
    # Keep this Python apart from any other one on the PC.
    $env:PYTHONNOUSERSITE = '1'
    Remove-Item Env:PYTHONHOME, Env:PYTHONPATH -ErrorAction SilentlyContinue
  }

  if (Test-PythonOk $venvPy) {
    $pyVer = Get-PythonVersion $venvPy
    if (-not $pyVer) { $pyVer = 'ready' }
    $pyWhere = '.venv'
    if ($builtIn) { $pyWhere = 'built in' }
    $pyLabel = "$pyVer ($pyWhere)"
    Ok "Python $pyVer ($pyWhere)"
  } else {
    $basePy = Find-SystemPython
    if (-not $basePy) {
      if (-not (Install-Python)) { return 1 }
      for ($i = 0; $i -lt 8 -and -not $basePy; $i++) {
        $basePy = Find-SystemPython
        if (-not $basePy) { Start-Sleep -Seconds 2 }
      }
    }
    if (-not $basePy) {
      Fatal "Python was installed but could not be found. Install Python 3.12 from python.org and run the launcher again."
    }
    $baseVer = Get-PythonVersion $basePy
    if ($baseVer) { Ok "Python $baseVer ($basePy)" } else { Ok "Python: $basePy" }
    if (Test-Path -LiteralPath $venvDir) {
      Warn "The old .venv folder cannot be used; rebuilding it."
      try {
        Remove-Item -LiteralPath $venvDir -Recurse -Force
      } catch {
        Fatal "Could not rebuild .venv. Close other TwistClip windows and run the launcher again."
      }
    }
    # Run python -m venv <dir> (arguments quoted for paths with spaces).
    $venvArgs = Join-Args @('-m', 'venv', $venvDir)
    $venvRes = Invoke-UiProcess -FilePath $basePy -Arguments $venvArgs -WorkingDirectory $Root -Label 'Creating the Python environment (.venv)' -TimeoutSec 600
    if ($venvRes.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $venvPy -PathType Leaf)) {
      $detail = Get-UiLastLine -StdErr $venvRes.StdErr -StdOut $venvRes.StdOut
      if ($detail) { Say "    $detail" 'DarkGray' }
      Fatal "Could not create the Python environment. Make sure Python's venv module is installed."
    }
    $venvVer = Get-PythonVersion $venvPy
    if (-not $venvVer) { $venvVer = $baseVer }
    if (-not $venvVer) { $venvVer = 'ready' }
    $pyLabel = "$venvVer (.venv)"
  }

  # ---- 4. Python packages (first run, or when pyproject.toml changes) ---- #
  $marker = Join-Path $venvDir '.twistclip-ready'
  $pyproj = Join-Path $Root 'pyproject.toml'
  $pyHash = ''
  try { $pyHash = (Get-FileHash -LiteralPath $pyproj -Algorithm SHA256).Hash } catch {}
  $readyHash = ''
  $markerRaw = ''
  if (Test-Path -LiteralPath $marker -PathType Leaf) {
    try {
      $markerRaw = (Get-Content -LiteralPath $marker -Raw -ErrorAction Stop).Trim()
      if ($markerRaw -match '^[0-9a-fA-F]{64}$') {
        $readyHash = $markerRaw.ToUpperInvariant()
      } elseif ($pyHash) {
        # Older launcher stored the install time. Migrate it without reinstalling
        # when pyproject.toml has not changed since that install.
        try {
          $stampTime = [datetimeoffset]::Parse($markerRaw, [Globalization.CultureInfo]::InvariantCulture).UtcDateTime
          if ($stampTime -ge (Get-Item -LiteralPath $pyproj).LastWriteTimeUtc) { $readyHash = $pyHash }
        } catch {}
      }
    } catch {}
  }
  Show-Busy 'Checking Python packages'
  $needInstall = -not (Test-PythonDeps $venvPy)
  if (-not $needInstall -and $pyHash) {
    if ($readyHash -ne $pyHash) { $needInstall = $true }
  }
  $packagesLabel = ''
  if ($needInstall) {
    # Equivalent of: pip install --disable-pip-version-check --no-input -e <project>
    $pipArgs = Join-Args @('-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '-e', $Root)
    $pipRes = Invoke-UiProcess -FilePath $venvPy -Arguments $pipArgs -WorkingDirectory $Root -Label 'Installing Python packages (first run, can take a minute)'
    $pipCode = [int]$pipRes.ExitCode
    if ($pipCode -ne 0) {
      $pipDiag = @()
      if ($pipRes.StdErr) { $pipDiag += @($pipRes.StdErr) }
      if ($pipRes.StdOut) { $pipDiag += @($pipRes.StdOut) }
      $pipTail = @($pipDiag | Where-Object { ([string]$_).Trim().Length -gt 0 } | Select-Object -Last 12)
      if ($pipTail.Count -gt 0) {
        Say "    pip said:" 'DarkGray'
        foreach ($line in $pipTail) { Say ("    " + [string]$line) 'Red' }
      }
      Fatal "Could not install the Python packages. Check the internet connection and run the launcher again."
    }

    if ($pyHash) {
      Set-Content -LiteralPath $marker -Value $pyHash -Encoding ASCII
    } else {
      Set-Content -LiteralPath $marker -Value (Get-Date).ToString('o') -Encoding ASCII
    }
    $packagesLabel = 'installed'
    Ok "Python packages installed"
  } else {
    if ($pyHash -and $markerRaw -ne $pyHash) {
      try { Set-Content -LiteralPath $marker -Value $pyHash -Encoding ASCII } catch {}
    }
    $packagesLabel = 'ready'
    Ok "Python packages are ready"
  }

  # ---- 4b. ClipsAI (optional scorer) -------------------------------------- #
  $clipsaiOk = $false
  Show-Busy 'Checking the clip finder'
  try {
    & $venvPy -c "import clipsai" 2>$null
    if ($LASTEXITCODE -eq 0) { $clipsaiOk = $true }
  } catch {}
  $clipsaiLabel = ''
  # A failed install fails the same way until Python changes, so do not repeat it on every start.
  $clipsaiFailed = Join-Path $venvDir '.twistclip-clipsai-failed'
  $clipsaiPy = Get-PythonVersion $venvPy
  $clipsaiSkip = $false
  if (-not $clipsaiOk -and (Test-Path -LiteralPath $clipsaiFailed -PathType Leaf)) {
    try { $clipsaiSkip = ((Get-Content -LiteralPath $clipsaiFailed -Raw -ErrorAction Stop).Trim() -eq $clipsaiPy) } catch {}
  }
  if ($clipsaiSkip) {
    if ($script:UiPro) {
      Write-Mark '' 0x00B7 "Clip finder: built-in (the optional ClipsAI does not install on Python $clipsaiPy)" 'DarkGray'
    } else {
      Warn "ClipsAI did not install on Python $clipsaiPy before; using the heuristic scorer."
      Say "    To try again, delete: $clipsaiFailed" 'DarkGray'
    }
    $clipsaiLabel = 'not installed - heuristic scorer'
  } elseif (-not $clipsaiOk -and $builtIn) {
    # Not part of the installed copy: it would download for minutes on the first start.
    $clipsaiLabel = 'not installed - heuristic scorer'
  } elseif (-not $clipsaiOk) {
    Clear-Busy
    Write-Host ''
    Write-UiBoxTop 'Cyan'
    Write-UiBoxTitle 'CLIPSAI  -  optional smart clip finder' 'Cyan'
    Write-UiBoxBottom 'Cyan'
    Say "    Adds AI topic-shift clip detection. The first install downloads extra packages." 'Gray'
    Say "    Press C to cancel and install it later - TWISTCLIP still works without it." 'DarkGray'
    Say ""
    $clipsaiArgs = Join-Args @('-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '--timeout', '300', '--retries', '5', 'clipsai>=0.2')
    $oldPref3 = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $clipsaiCode = 1
    $clipsaiCancelled = $false
    $clipsaiStdOut = [string[]]@()
    $clipsaiStdErr = [string[]]@()
    for ($attempt = 1; $attempt -le 2; $attempt++) {
      $label = 'Installing ClipsAI... first install can take a few minutes'
      if ($attempt -gt 1) { $label = 'Retrying ClipsAI install (attempt 2 of 2)...' }
      $res = Invoke-UiProcess -FilePath $venvPy -Arguments $clipsaiArgs -WorkingDirectory $Root -Label $label -AllowCancel
      $clipsaiCode = [int]$res.ExitCode
      $clipsaiStdOut = [string[]]@($res.StdOut)
      $clipsaiStdErr = [string[]]@($res.StdErr)
      if ($res.Cancelled) { $clipsaiCancelled = $true; break }
      if ($clipsaiCode -eq 0) { break }
      if ($attempt -lt 2) {
        Clear-UiSpinner
        Warn "ClipsAI install attempt $attempt failed. Retrying in 5 seconds... (press C to cancel)"
        if (Wait-UiCancel 5) { $clipsaiCancelled = $true; break }
      }
    }
    $ErrorActionPreference = $oldPref3
    if ($clipsaiCancelled) {
      Clear-UiSpinner
      Warn "ClipsAI install cancelled. Using the heuristic scorer for now."
      Say "    Install it later by starting TWISTCLIP again and letting ClipsAI finish." 'DarkGray'
      $clipsaiLabel = 'skipped - install later'
    } elseif ($clipsaiCode -eq 0) {
      Ok "ClipsAI installed"
      $clipsaiLabel = 'installed'
    } else {
      Warn "ClipsAI could not be installed; the heuristic scorer will be used."
      try { Set-Content -LiteralPath $clipsaiFailed -Value $clipsaiPy -Encoding ASCII } catch {}
      $diag = @()
      if ($clipsaiStdErr) { $diag += @($clipsaiStdErr | Where-Object { ([string]$_).Trim().Length -gt 0 }) }
      if ($clipsaiStdOut) { $diag += @($clipsaiStdOut | Where-Object { ([string]$_).Trim().Length -gt 0 }) }
      foreach ($line in ($diag | Select-Object -Last 6)) { Say ("    " + ([string]$line).TrimEnd()) 'DarkGray' }
      $clipsaiLabel = 'not installed - heuristic scorer'
    }
  } else {
    Ok "ClipsAI is ready"
    $clipsaiLabel = 'ready'
  }

  # ---- 5. ffmpeg / ffprobe ------------------------------------------------ #
  Show-Busy 'Checking the video tools'
  $ffDir = Find-FfmpegDir
  if (-not $ffDir) { $ffDir = Install-Ffmpeg }
  $ffLabel = ''
  if ($ffDir) {
    $env:TWISTCLIP_FFMPEG = Join-Path $ffDir 'ffmpeg.exe'
    $env:TWISTCLIP_FFPROBE = Join-Path $ffDir 'ffprobe.exe'
    $ffVer = Get-FfmpegVersion $ffDir
    if ($ffVer) {
      $ffLabel = $ffVer
      Ok ("ffmpeg " + ($ffVer -split '-')[0] + " is ready")
    } else {
      $ffLabel = 'ready'
      Ok "ffmpeg ready ($ffDir)"
    }
  } else {
    $ffLabel = 'missing'
    Warn "ffmpeg is not available. The app still opens, but clips and faceless videos need ffmpeg."
  }

  Add-UninstallLink

  # ---- 6. start the web app ----------------------------------------------- #
  $url = "http://localhost:$chosen/"
  $buildLabel = 'dev'
  try {
    $shaNow = Get-LocalSha
    if ($shaNow) { $buildLabel = Get-ShortSha $shaNow }
  } catch {}
  Clear-Busy
  if ($script:UiPro) {
    Write-Host ''
    Write-UiBoxTop
    $script:UiInCard = $true
    Write-Field 'Address' $url 'Cyan'
    Write-Field 'Your data' (Get-DataDir) 'Gray'
    Write-Field 'Folder' $Root 'Gray'
    $script:UiInCard = $false
    Write-UiBoxBottom
    Write-Host ''
    Write-Ui '   Keep this window open while you use TwistClip. Press Ctrl+C to stop.' 'DarkGray'
    Write-Host ''
    # The server then writes one clean line when it is really up (see cmd_serve).
    $env:TWISTCLIP_LAUNCHER_UI = '1'
  } else {
    Write-Host ''
    Write-Rule '=' 'DarkCyan'
    Write-Host "   TWISTCLIP READY" -ForegroundColor Green
    Write-Field 'Version' ("v{0}  (build {1})" -f (Get-AppVersion), $buildLabel) 'White'
    Write-Field 'URL' $url 'Cyan'
    if ($pyLabel) { Write-Field 'Python' $pyLabel 'White' }
    if ($packagesLabel) { Write-Field 'Packages' $packagesLabel 'White' }
    if ($clipsaiLabel) { Write-Field 'ClipsAI' $clipsaiLabel 'White' }
    if ($ffLabel) { Write-Field 'ffmpeg' $ffLabel 'White' }
    Write-Field 'Data' (Get-DataDir) 'Gray'
    Write-Rule '=' 'DarkCyan'
    Write-Host ''
    Step "Starting server..."
    Say "    Keep this window open while you use the app. Press Ctrl+C to stop." 'DarkGray'
    Say ""
  }

  $serverArgs = @('-X', 'utf8', '-m', 'twistclip.cli', 'serve', '--port', "$chosen", '--log-level', 'warning')
  if (-not $NoBrowser) { $serverArgs += '--open-browser' }
  if ($env:TWISTCLIP_WINDOW -eq '1') {
    # TwistClip.exe reads these lines to know when the app is up and where.
    & $venvPy @serverArgs | Out-Host
  } else {
    & $venvPy @serverArgs
  }
  $code = $LASTEXITCODE
  # 0 = normal stop, 130 / 0xC000013A = stopped with Ctrl+C or the window was closed
  $stoppedByUser = @(0, 130, -1073741510, 3221225786)
  if ($stoppedByUser -notcontains $code) {
    Fatal "TwistClip stopped with exit code $code. See the messages above."
  }
  return 0
}

if ($env:TWISTCLIP_LAUNCHER_LIB_ONLY -eq '1') { return }

try {
  $result = Invoke-Main
  if ($null -eq $result) { $result = 0 }
  exit ([int]$result)
} catch {
  Fail "Unexpected error: $($_.Exception.Message)"
  if (-not $NoPause) {
    try { Read-Host "Press Enter to close" | Out-Null } catch {}
  }
  exit 1
}
