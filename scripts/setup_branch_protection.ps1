<#
.SYNOPSIS
    为 GitHub 仓库的 main 分支配置保护规则（幂等，可重复执行）。

.DESCRIPTION
    令牌来源优先级：-Token 参数 > 环境变量 GITHUB_TOKEN > 本机 Git 凭据管理器。
    仓库来源：-Repo 参数 > origin 远端地址自动解析。

    默认对应「严格」档：禁直推、必须 PR、必须 CI、至少 1 人 approve、
    禁强推、禁删除、会话须解决、管理员同样受限。

.EXAMPLE
    .\scripts\setup_branch_protection.ps1 -DryRun

.EXAMPLE
    $env:GITHUB_TOKEN = "github_pat_xxx"
    .\scripts\setup_branch_protection.ps1

.EXAMPLE
    # 单人开发：不要求 approve，其余严格项保留
    .\scripts\setup_branch_protection.ps1 -Approvals 0

.EXAMPLE
    # 清空仓库现有的推送限制（默认会保留已有 restrictions）
    .\scripts\setup_branch_protection.ps1 -ClearRestrictions
#>
param(
    [string]$Repo = "",
    [string]$Branch = "main",
    # 审核 #110：GitHub 只接受 0-6，参数绑定阶段就拦住 -Approvals -1 / 7 这类笔误
    [ValidateRange(0, 6)][int]$Approvals = 1,
    [string[]]$Contexts = @("变更日志校验"),
    [string]$Token = "",
    [switch]$NoEnforceAdmins,
    # 默认保留仓库已有的推送限制；只有显式传入该开关才清空
    [switch]$ClearRestrictions,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Resolve-Repo {
    if ($Repo) { return $Repo }
    $url = git remote get-url origin 2>$null
    if (-not $url) { throw "未找到 origin 远端，请先用 -Repo owner/name 指定" }
    if ($url -match '[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$') {
        return "$($Matches[1])/$($Matches[2])"
    }
    throw "无法从远端地址解析仓库名：$url"
}

function Resolve-Token {
    if ($Token) { return $Token }
    if ($env:GITHUB_TOKEN) { return $env:GITHUB_TOKEN }

    # 通过重定向标准输入读取本机凭据，避免依赖 PowerShell 管道到原生命令的行为差异
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = "git"
    $psi.Arguments = "credential fill"
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true

    $proc = [System.Diagnostics.Process]::Start($psi)
    # 两个输出流都要异步读走：任一管道写满缓冲区都会让 WaitForExit 死锁
    $stdoutTask = $proc.StandardOutput.ReadToEndAsync()
    $stderrTask = $proc.StandardError.ReadToEndAsync()
    $proc.StandardInput.Write("protocol=https`nhost=github.com`n`n")
    $proc.StandardInput.Close()
    if (-not $proc.WaitForExit(10000)) {
        try { $proc.Kill() } catch { }
        throw "读取 Git 凭据超时（10 秒），请设置 GITHUB_TOKEN 或传入 -Token"
    }
    $out = $stdoutTask.Result
    try { $null = $stderrTask.Result } catch { }

    $match = [regex]::Match($out, "(?m)^password=(.+)$")
    if (-not $match.Success) { throw "未取到令牌，请设置 GITHUB_TOKEN 或传入 -Token" }
    return $match.Groups[1].Value.Trim()
}

$repoPath = Resolve-Repo
if ($repoPath -notmatch '^[^/\s]+/[^/\s]+$') {
    throw "仓库名应为 owner/name 形式：$repoPath"
}
# 审核 #111：分支名合法包含 '/'（如 feature/login），直接插进 URL 会拼出不存在的路径
# 而得到 404；GitHub API 要求把整段分支名编码（'/' → %2F）。仓库名里的 '/' 是分隔符，
# 不能编码，因此只对分支名转义。
$branchPath = [Uri]::EscapeDataString($Branch)
$apiBase = "https://api.github.com/repos/$repoPath/branches/$branchPath/protection"

function New-ProtectionBody($Restrictions) {
    return [ordered]@{
        required_status_checks           = [ordered]@{
            strict   = $true
            contexts = @($Contexts)
        }
        enforce_admins                   = -not $NoEnforceAdmins
        required_pull_request_reviews    = [ordered]@{
            dismiss_stale_reviews           = $true
            require_code_owner_reviews      = $false
            required_approving_review_count = $Approvals
            require_last_push_approval      = $false
        }
        # 默认保留仓库现有的推送限制；只有显式 -ClearRestrictions 才置 null
        restrictions                     = $Restrictions
        required_linear_history          = $false
        allow_force_pushes               = $false
        allow_deletions                  = $false
        block_creations                  = $false
        required_conversation_resolution = $true
        lock_branch                      = $false
        allow_fork_syncing               = $false
    }
}

Write-Host "仓库：$repoPath"
Write-Host "分支：$Branch"
Write-Host "强度：评审人数 $Approvals；管理员受限 $(-not $NoEnforceAdmins)；必过检查 $($Contexts -join ', ')"

if ($DryRun) {
    Write-Host "`n[DryRun] 将提交以下配置：" -ForegroundColor Yellow
    Write-Host ((New-ProtectionBody $null) | ConvertTo-Json -Depth 10)
    Write-Host "提示：restrictions 实际执行时会沿用仓库现有推送限制；只有显式 -ClearRestrictions 才清空。" -ForegroundColor Yellow
    return
}

$token = Resolve-Token
$headers = @{
    Authorization        = "Bearer $token"
    Accept               = "application/vnd.github+json"
    "X-GitHub-Api-Version" = "2022-11-28"
    "User-Agent"         = "idca-branch-protection"
}

# 读取现有保护并沿用其中的推送限制（users / teams / apps）；读取失败按未配置处理
$restrictions = $null
if (-not $ClearRestrictions) {
    try {
        $current = Invoke-RestMethod -Method Get -Uri $apiBase -Headers $headers
        $restrictions = $current.restrictions
    } catch {
        $restrictions = $null
    }
}

$payload = (New-ProtectionBody $restrictions) | ConvertTo-Json -Depth 10
$bytes = [System.Text.Encoding]::UTF8.GetBytes($payload)

try {
    Invoke-RestMethod -Method Put -Uri $apiBase -Headers $headers -Body $bytes -ContentType "application/json; charset=utf-8" | Out-Null
    Write-Host "`n保护规则已应用。" -ForegroundColor Green
}
catch {
    # 审核 #66：DNS 失败 / 连接超时 / TLS 握手失败时 Response 为 $null，直接访问
    # $_.Exception.Response.StatusCode 会再抛一个异常，把真实原因盖掉。
    $status = $null
    try { $status = $_.Exception.Response.StatusCode.value__ } catch { $status = $null }
    $detail = $_.ErrorDetails.Message
    if ($status) {
        Write-Host "`n应用失败：HTTP $status" -ForegroundColor Red
    } else {
        Write-Host ("`n应用失败（未收到 HTTP 响应）：" + $_.Exception.Message) -ForegroundColor Red
    }
    if ($detail) { Write-Host $detail }
    if ($detail -match "Upgrade to GitHub Pro") {
        Write-Host "原因：GitHub 免费账号的私有仓库不支持分支保护。"
        Write-Host "处理：申请 GitHub Student Developer Pack 或升级 Pro 后重跑本脚本；或改用公开仓库。"
    }
    elseif ($status -eq 403) {
        Write-Host "提示：令牌需具备该仓库的 Administration 写权限（经典令牌需 repo 范围，且为仓库管理员）。"
    }
    elseif ($status -eq 404) {
        Write-Host "提示：仓库、分支或权限不可见。确认分支已推送且令牌可访问该仓库。"
    }
    exit 1
}

# 应用成功后的校验是附加动作：网络抖动不应把成功结果变成非零退出
try {
    $check = Invoke-RestMethod -Method Get -Uri $apiBase -Headers $headers
} catch {
    Write-Host "`n保护规则已应用，但校验读取失败：$($_.Exception.Message)" -ForegroundColor Yellow
    Write-Host "可稍后重跑本脚本（幂等）或到仓库 Settings → Branches 查看。" -ForegroundColor Yellow
    return
}
Write-Host ""
Write-Host "校验结果："
Write-Host "  必过检查    ：$($check.required_status_checks.contexts -join ', ')（严格同步：$($check.required_status_checks.strict)）"
Write-Host "  评审人数    ：$($check.required_pull_request_reviews.required_approving_review_count)"
Write-Host "  管理员受限  ：$($check.enforce_admins.enabled)"
Write-Host "  允许强推    ：$($check.allow_force_pushes.enabled)"
Write-Host "  允许删除    ：$($check.allow_deletions.enabled)"
