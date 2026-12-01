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
#>
param(
    [string]$Repo = "",
    [string]$Branch = "main",
    [int]$Approvals = 1,
    [string[]]$Contexts = @("变更日志校验"),
    [string]$Token = "",
    [switch]$NoEnforceAdmins,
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
    $cred = @("protocol=https", "host=github.com", "") | git credential fill 2>$null
    $line = $cred | Where-Object { $_ -like "password=*" } | Select-Object -First 1
    if (-not $line) { throw "未取到令牌，请设置 GITHUB_TOKEN 或传入 -Token" }
    return $line.Substring(9)
}

$repoPath = Resolve-Repo
$apiBase = "https://api.github.com/repos/$repoPath/branches/$Branch/protection"

$body = [ordered]@{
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
    restrictions                     = $null
    required_linear_history          = $false
    allow_force_pushes               = $false
    allow_deletions                  = $false
    block_creations                  = $false
    required_conversation_resolution = $true
    lock_branch                      = $false
    allow_fork_syncing               = $false
}

$payload = $body | ConvertTo-Json -Depth 10

Write-Host "仓库：$repoPath"
Write-Host "分支：$Branch"
Write-Host "强度：评审人数 $Approvals；管理员受限 $(-not $NoEnforceAdmins)；必过检查 $($Contexts -join ', ')"

if ($DryRun) {
    Write-Host "`n[DryRun] 将提交以下配置：" -ForegroundColor Yellow
    Write-Host $payload
    return
}

$token = Resolve-Token
$headers = @{
    Authorization        = "Bearer $token"
    Accept               = "application/vnd.github+json"
    "X-GitHub-Api-Version" = "2022-11-28"
    "User-Agent"         = "idca-branch-protection"
}
$bytes = [System.Text.Encoding]::UTF8.GetBytes($payload)

try {
    Invoke-RestMethod -Method Put -Uri $apiBase -Headers $headers -Body $bytes -ContentType "application/json; charset=utf-8" | Out-Null
    Write-Host "`n保护规则已应用。" -ForegroundColor Green
}
catch {
    $code = $_.Exception.Response.StatusCode.value__
    Write-Host "`n应用失败：HTTP $code" -ForegroundColor Red
    Write-Host $_.ErrorDetails.Message
    if ($code -eq 403) {
        Write-Host "提示：令牌需具备该仓库的 Administration 写权限（经典令牌需 repo 范围，且为仓库管理员）。"
    }
    if ($code -eq 404) {
        Write-Host "提示：仓库、分支或权限不可见。确认分支已推送且令牌可访问该仓库。"
    }
    exit 1
}

$check = Invoke-RestMethod -Method Get -Uri $apiBase -Headers $headers
Write-Host ""
Write-Host "校验结果："
Write-Host "  必过检查    ：$($check.required_status_checks.contexts -join ', ')（严格同步：$($check.required_status_checks.strict)）"
Write-Host "  评审人数    ：$($check.required_pull_request_reviews.required_approving_review_count)"
Write-Host "  管理员受限  ：$($check.enforce_admins.enabled)"
Write-Host "  允许强推    ：$($check.allow_force_pushes.enabled)"
Write-Host "  允许删除    ：$($check.allow_deletions.enabled)"
