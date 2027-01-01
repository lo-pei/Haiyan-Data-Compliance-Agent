# IDCA desktop trial launcher (Windows): start local API/web if needed, then open
# the app in a dedicated Edge/Chrome app-mode window with its own profile.
# This is a lightweight desktop window, not an offline installer.
# NOTE: this file contains non-ASCII literals (e.g. the 海晏 window title) and must be
# saved as UTF-8 **with BOM**; Windows PowerShell 5.1 reads BOM-less scripts as ANSI
# (GBK on zh-CN) and would garble those literals (review #109).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $Root "var"
if (-not (Test-Path -LiteralPath $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }
$LogFile = Join-Path $LogDir "desktop-launch.log"

# Some development/harness shells export NO_PROXY with bracketed IPv6 entries
# like "[::1]"; httpx rejects those when constructing its client. Normalize the
# list before starting the API so model calls work in those environments too.
foreach ($proxyName in @("NO_PROXY", "no_proxy")) {
  $proxyValue = [Environment]::GetEnvironmentVariable($proxyName)
  if ($proxyValue) {
    $cleanedProxy = (($proxyValue -split ",") |
      ForEach-Object { $_.Trim().Trim("[", "]") } |
      Where-Object { $_ }) -join ","
    [Environment]::SetEnvironmentVariable($proxyName, $cleanedProxy)
  }
}

function Write-Log([string]$Message) {
  $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
  Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8
}

function Test-Url([string]$Url, [int]$TimeoutSec = 2) {
  try {
    $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec $TimeoutSec -ErrorAction Stop
    return $response.StatusCode -ge 200 -and $response.StatusCode -lt 500
  } catch {
    # 审核 #106：PS 5.1 下 -ErrorAction Stop 对任何非 2xx 都抛异常，上一行只在 2xx 时执行。
    # 服务端已应答（状态码 < 500）说明端口已在提供服务，不能判成“还没起来”而空等 90/150 秒。
    $statusCode = $null
    try { $statusCode = [int]$_.Exception.Response.StatusCode } catch { $statusCode = $null }
    if ($null -eq $statusCode) { return $false }
    return $statusCode -ge 200 -and $statusCode -lt 500
  }
}

function Test-Port([int]$Port) {
  $client = $null
  try {
    $client = New-Object System.Net.Sockets.TcpClient
    $async = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
    if (-not $async.AsyncWaitHandle.WaitOne(800)) { return $false }
    $client.EndConnect($async)
    return $true
  } catch {
    return $false
  } finally {
    if ($client) { $client.Close() }
  }
}

function Wait-Url([string]$Url, [int]$TimeoutSeconds = 90) {
  $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
  while ((Get-Date) -lt $deadline) {
    if (Test-Url $Url) { return $true }
    Start-Sleep -Milliseconds 700
  }
  return $false
}

# 受限语言模式 / 编译失败时只跳过窗口描边，不能阻断启动。
$DwmWindowReady = $false
if ("IdcaDwmWindow" -as [type]) {
  $DwmWindowReady = $true
} else {
  try {
    Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class IdcaDwmWindow {
  [DllImport("dwmapi.dll")]
  private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);
  public static int PaintWhite(IntPtr hwnd) {
    int caption = 0x00F4F6F7; // COLORREF #F7F6F4 (white series)
    int text = 0x00241B14;    // COLORREF #141B24
    int border = caption;
    int hrCaption = DwmSetWindowAttribute(hwnd, 35, ref caption, sizeof(int));
    int hrText = DwmSetWindowAttribute(hwnd, 36, ref text, sizeof(int));
    int hrBorder = DwmSetWindowAttribute(hwnd, 34, ref border, sizeof(int));
    return hrCaption != 0 ? hrCaption : (hrBorder != 0 ? hrBorder : hrText);
  }
}
"@
    $DwmWindowReady = $true
  } catch {
    Write-Log ("Window frame color unavailable: " + $_.Exception.Message)
  }
}

function Set-AppWindowWhite {
  if (-not $DwmWindowReady) {
    Write-Log "Window frame color skipped: DWM helper unavailable."
    return
  }
  $deadline = (Get-Date).AddSeconds(20)
  while ((Get-Date) -lt $deadline) {
    # 审核 #107：窗口描边只是锦上添花，进程枚举（含 MainWindowTitle 访问）可能因权限/进程
    # 已退出而抛错；不能让它的异常中断真正的启动流程。
    $windows = @()
    try {
      $windows = @(Get-Process -ErrorAction SilentlyContinue |
        Where-Object {
          $_.MainWindowHandle -ne 0 -and
          ($_.MainWindowTitle -like '*IDCA*' -or $_.MainWindowTitle -like '*海晏*')
        })
    } catch {
      Write-Log ("Window enumeration failed: " + $_.Exception.Message)
      return
    }
    if ($windows.Count -gt 0) {
      foreach ($window in $windows) {
        try {
          $hr = [IdcaDwmWindow]::PaintWhite($window.MainWindowHandle)
          Write-Log ("Window frame color result: 0x{0:X8}" -f $hr)
        } catch {
          Write-Log ("Window frame color failed: " + $_.Exception.Message)
        }
      }
      return
    }
    Start-Sleep -Milliseconds 500
  }
  Write-Log "Window frame color skipped: IDCA window not found."
}

$BackendBase = "http://127.0.0.1:8000"
$FrontendBase = "http://127.0.0.1:3000"

Write-Log "Launch requested."

try {
  if (-not (Test-Port 8000)) {
    $Python = Join-Path $Root ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $Python)) {
      throw "Python venv not found: $Python"
    }
    Write-Log "Starting API server..."
    # 审核 #108：原来输出全部丢弃且不记录 PID，uvicorn 起不来时无从排查；改为落到
    # var\api-server.*.log 并记录 PID（stdout/stderr 不能指向同一个文件）。
    $ApiOut = Join-Path $LogDir "api-server.out.log"
    $ApiErr = Join-Path $LogDir "api-server.err.log"
    $apiProcess = Start-Process -FilePath $Python `
      -ArgumentList @("-m", "uvicorn", "idca.api.main:app", "--host", "127.0.0.1", "--port", "8000") `
      -WorkingDirectory $Root -WindowStyle Hidden -PassThru `
      -RedirectStandardOutput $ApiOut -RedirectStandardError $ApiErr
    Write-Log ("API server started (pid {0}); logs: {1} / {2}" -f $apiProcess.Id, $ApiOut, $ApiErr)
  } else {
    Write-Log "API server already running."
  }

  if (-not (Test-Port 3000)) {
    $WebDir = Join-Path $Root "apps\web"
    if (-not (Test-Path -LiteralPath $WebDir)) {
      throw "Web directory not found: $WebDir"
    }
    Write-Log "Starting web dev server..."
    # 审核 #108：同 API，保留 npm 输出与 PID，便于定位 next dev 启动失败。
    $WebOut = Join-Path $LogDir "web-server.out.log"
    $WebErr = Join-Path $LogDir "web-server.err.log"
    $webProcess = Start-Process -FilePath "cmd.exe" `
      -ArgumentList @("/c", "npm run dev") `
      -WorkingDirectory $WebDir -WindowStyle Hidden -PassThru `
      -RedirectStandardOutput $WebOut -RedirectStandardError $WebErr
    Write-Log ("Web dev server started (pid {0}); logs: {1} / {2}" -f $webProcess.Id, $WebOut, $WebErr)
  } else {
    Write-Log "Web server already running."
  }

  if (-not (Wait-Url "$BackendBase/healthz" 90)) {
    throw "API did not become ready: $BackendBase/healthz"
  }
  if (-not (Wait-Url $FrontendBase 150)) {
    throw "Web did not become ready: $FrontendBase"
  }

  $ElectronExe = Join-Path $Root "desktop\node_modules\electron\dist\electron.exe"
  if (Test-Path -LiteralPath $ElectronExe) {
    Write-Log "Opening Electron desktop window..."
    # Some harness/dev environments export ELECTRON_RUN_AS_NODE=1; remove it so
    # Electron starts as a GUI app (a normal double-click never has this set).
    Remove-Item Env:\ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
    Start-Process -FilePath $ElectronExe -ArgumentList @("`"$(Join-Path $Root "desktop")`"") `
      -WorkingDirectory $Root | Out-Null
  } else {
    $Browser = $null
    foreach ($candidate in @(
      "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
      "${env:ProgramFiles}\Microsoft\Edge\Application\msedge.exe",
      "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
      "${env:ProgramFiles}\Google\Chrome\Application\chrome.exe"
    )) {
      if ($candidate -and (Test-Path -LiteralPath $candidate)) { $Browser = $candidate; break }
    }
    if (-not $Browser) {
      throw "Electron, Edge and Chrome were not found. Open http://127.0.0.1:3000 in a browser."
    }

    $ProfileDir = Join-Path $env:LOCALAPPDATA "IDCA\desktop-profile"
    New-Item -ItemType Directory -Path $ProfileDir -Force | Out-Null
    Write-Log "Electron not installed; opening Edge/Chrome app window with $Browser"
    Start-Process -FilePath $Browser -ArgumentList @(
      "--app=$FrontendBase",
      "--window-size=1320,900",
      # 用户名/目录可能含空格，PS 5.1 的 -ArgumentList 不会自动补引号
      "--user-data-dir=`"$ProfileDir`"",
      "--no-first-run",
      "--no-default-browser-check"
    ) | Out-Null
    Set-AppWindowWhite
  }
  Write-Log "Done."
  exit 0
} catch {
  Write-Log ("ERROR: " + $_.Exception.Message)
  Write-Host ("海晏 desktop launcher failed: " + $_.Exception.Message)
  exit 1
}
