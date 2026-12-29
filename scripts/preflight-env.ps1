<#
.SYNOPSIS
    只读开工前环境清场体检脚本（0 号门禁 · 零副作用）。
.DESCRIPTION
    在派发新 Spec 编码前，只读核查 Docker 卫生、宿主可用内存、磁盘空间、临时缓存目录、
    主工作树状态与 GitHub CLI 凭据。本脚本绝不自动重启 Docker，也不删除任何容器、镜像、卷或文件。
    输出 PASS / NEEDS_OWNER_CLEANUP / BLOCKED，供总控会话决定直接开工或先停下请老板清理。
.EXAMPLE
    pwsh -NoProfile -File scripts/preflight-env.ps1
    pwsh -NoProfile -File scripts/preflight-env.ps1 -TempRoot "E:\Temp\ai-coding" -SkipDocker
#>
[CmdletBinding()]
param(
    [string]$TempRoot = "E:\Temp\ai-coding",
    [int]$MinFreeRamGB = 4,
    [int]$BlockFreeRamGB = 2,
    [int]$MinFreeDiskGB = 20,
    [int]$MaxExitedContainers = 20,
    [int]$MaxDockerNetworks = 15,
    [double]$MaxTempProjectGB = 5.0,
    [switch]$SkipDocker,
    [switch]$SkipGitHub,
    [switch]$Json
)

$ErrorActionPreference = "SilentlyContinue"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$projectName = Split-Path -Leaf $repoRoot

$findings = New-Object System.Collections.Generic.List[object]
function Add-Finding {
    param([string]$Area, [string]$Level, [string]$Summary, [string]$Action)
    $findings.Add([PSCustomObject]@{
        area    = $Area
        level   = $Level   # OK | WARN | BLOCK
        summary = $Summary
        action  = $Action
    })
}

# 1. Host RAM & competing heavy processes
try {
    $os = Get-CimInstance Win32_OperatingSystem
    $freeRamGB = [Math]::Round($os.FreePhysicalMemory / 1MB, 2)
    $totalRamGB = [Math]::Round($os.TotalVisibleMemorySize / 1MB, 2)
    $heavy = @(Get-Process -Name ffmpeg,HandBrakeCLI,blender,obs64 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name -Unique)
    if ($freeRamGB -lt $BlockFreeRamGB) {
        Add-Finding "HostRAM" "BLOCK" "可用物理内存仅 ${freeRamGB} GB / ${totalRamGB} GB（低于阻断线 ${BlockFreeRamGB} GB）" "请老板先关闭高耗内存进程或等待并发重任务结束后再开工。"
    } elseif ($freeRamGB -lt $MinFreeRamGB -or $heavy.Count -gt 0) {
        $extra = if ($heavy.Count -gt 0) { "；检测到重负载进程：$($heavy -join ', ')" } else { "" }
        Add-Finding "HostRAM" "WARN" "可用物理内存 ${freeRamGB} GB / ${totalRamGB} GB（建议 >= ${MinFreeRamGB} GB）${extra}" "建议错峰或清理占内存任务；编码期间严格执行本机重型验证单通道互斥。"
    } else {
        Add-Finding "HostRAM" "OK" "可用物理内存 ${freeRamGB} GB / ${totalRamGB} GB" ""
    }
} catch {
    Add-Finding "HostRAM" "WARN" "未能读取宿主内存信息：$($_.Exception.Message)" "请人工确认宿主机可用内存充足（>= ${MinFreeRamGB} GB）。"
}

# 2. Disk free space (repo drive + temp drive + C:)
$drivesToCheck = New-Object System.Collections.Generic.HashSet[string]
foreach ($p in @("C:\", $repoRoot, $TempRoot)) {
    if ($p -and $p.Length -ge 2 -and $p[1] -eq ':') {
        [void]$drivesToCheck.Add($p.Substring(0, 1).ToUpperInvariant())
    }
}
foreach ($dl in $drivesToCheck) {
    $drv = Get-PSDrive -Name $dl -ErrorAction SilentlyContinue
    if ($null -ne $drv) {
        $freeGB = [Math]::Round($drv.Free / 1GB, 1)
        if ($freeGB -lt $MinFreeDiskGB) {
            Add-Finding "Disk_${dl}" "BLOCK" "${dl}: 剩余空间仅 ${freeGB} GB（低于阈值 ${MinFreeDiskGB} GB）" "请老板清理 ${dl}: 空间后再开工，避免容器/构建中途爆盘。"
        } else {
            Add-Finding "Disk_${dl}" "OK" "${dl}: 剩余空间 ${freeGB} GB" ""
        }
    }
}

# 3. Temp artifacts under TempRoot for this project
if (Test-Path $TempRoot) {
    $dirs = @(Get-ChildItem -Path $TempRoot -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -like "${projectName}-*" })
    $totalBytes = 0L
    $dirDetails = @()
    foreach ($d in $dirs) {
        $b = (Get-ChildItem -Path $d.FullName -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
        if ($null -eq $b) { $b = 0L }
        $totalBytes += [long]$b
        $mb = [Math]::Round($b / 1MB, 1)
        if ($mb -ge 50) { $dirDetails += "$($d.Name)(${mb}MB)" }
    }
    $totalGB = [Math]::Round($totalBytes / 1GB, 2)
    if ($totalGB -gt $MaxTempProjectGB) {
        Add-Finding "TempArtifacts" "WARN" "${TempRoot} 下本项目旧临时目录合计 ${totalGB} GB（阈值 ${MaxTempProjectGB} GB）：$($dirDetails -join ', ')" "建议清理已合入版本的临时目录（保留必要终审归档）后再开工。"
    } else {
        Add-Finding "TempArtifacts" "OK" "${TempRoot} 下本项目临时目录合计 ${totalGB} GB（目录数 $($dirs.Count)）" ""
    }
} else {
    Add-Finding "TempArtifacts" "OK" "临时根目录 ${TempRoot} 尚未建立或为空" ""
}

# 4. Docker hygiene (strictly read-only, never auto-restart or delete)
if (-not $SkipDocker) {
    $dockerCmd = Get-Command docker -ErrorAction SilentlyContinue
    if ($null -eq $dockerCmd) {
        Add-Finding "Docker" "WARN" "未检测到 docker CLI（若本 Spec 无需容器/PG 可跳过）" "若本 Spec 依赖 Docker/PostgreSQL，请先安装并启动 Docker Desktop。"
    } else {
        $ver = (& docker info --format '{{.ServerVersion}}' 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($ver) -or $ver -match 'error|cannot connect|failed') {
            Add-Finding "Docker" "BLOCK" "Docker 引擎不可达（严禁自动重启）：${ver}" "请老板手动启动 Docker Desktop 并确认就绪后再开工。"
        } else {
            $exited = @(& docker ps -a --filter "status=exited" --filter "status=created" -q 2>$null | Where-Object { $_ -ne "" }).Count
            $running = @(& docker ps -q 2>$null | Where-Object { $_ -ne "" }).Count
            $networks = @(& docker network ls -q 2>$null | Where-Object { $_ -ne "" }).Count
            $dfLines = @(& docker system df --format '{{.Type}}:{{.TotalCount}}:{{.Size}}:{{.Reclaimable}}' 2>$null)
            $dfSummary = ($dfLines -join '; ')
            $dockerIssues = @()
            if ($exited -gt $MaxExitedContainers) { $dockerIssues += "残留已停容器 ${exited} 个（>${MaxExitedContainers}）" }
            if ($networks -gt $MaxDockerNetworks) { $dockerIssues += "网络数 ${networks} 个（>${MaxDockerNetworks}，存在网段耗尽风险）" }
            if ($dfSummary -match 'Build Cache:[^;]*:([0-9.]+)GB') {
                if ([double]$Matches[1] -ge 15.0) { $dockerIssues += "Build Cache 占用 $($Matches[1]) GB（>=15GB）" }
            }
            if ($dockerIssues.Count -gt 0) {
                Add-Finding "Docker" "WARN" "Docker ${ver} 运行中（运行 ${running} / 已停 ${exited} / 网络 ${networks}），发现堆积：$($dockerIssues -join '；')；详情：${dfSummary}" "建议停下由老板确认精准清理本项目废弃测试容器、孤立网络/卷与构建缓存（白名单严格保护 n8n/dify 等非本项目资产与通用基础镜像）。"
            } else {
                Add-Finding "Docker" "OK" "Docker ${ver} 健康（运行 ${running} / 已停 ${exited} / 网络 ${networks}；${dfSummary}）" ""
            }
        }
    }
}

# 5. Git main worktree & leftover worktrees
$gitCmd = Get-Command git -ErrorAction SilentlyContinue
if ($null -ne $gitCmd) {
    $branch = (& git -C $repoRoot rev-parse --abbrev-ref HEAD 2>$null | Out-String).Trim()
    $porcelain = @(& git -C $repoRoot status --porcelain 2>$null | Where-Object { $_ -ne "" })
    $wtList = @(& git -C $repoRoot worktree list --porcelain 2>$null | Where-Object { $_ -like 'worktree *' })
    $extraWt = [Math]::Max(0, $wtList.Count - 1)
    if ($porcelain.Count -gt 0) {
        Add-Finding "GitWorktree" "WARN" "当前工作树（分支 ${branch}）存在 $($porcelain.Count) 项未提交改动，附加 worktree ${extraWt} 个" "主工作树应保持干净并停留在默认分支，请先核实或清理未提交改动。"
    } elseif ($extraWt -gt 3) {
        Add-Finding "GitWorktree" "WARN" "当前分支 ${branch} 工作树干净，但存在 ${extraWt} 个附加 worktree" "建议开工前核对并清理已合入旧版本的残留 worktree。"
    } else {
        Add-Finding "GitWorktree" "OK" "分支 ${branch} 工作树干净，附加 worktree ${extraWt} 个" ""
    }
}

# 6. GitHub CLI auth (if remote uses github.com)
if (-not $SkipGitHub) {
    $remoteUrl = (& git -C $repoRoot remote get-url origin 2>$null | Out-String).Trim()
    if ($remoteUrl -match 'github\.com') {
        $ghCmd = Get-Command gh -ErrorAction SilentlyContinue
        if ($null -eq $ghCmd) {
            Add-Finding "GitHubAuth" "WARN" "仓库已绑定 GitHub 远端但未找到 gh CLI" "请确认 gh CLI 安装或改用纯本地模式。"
        } else {
            & gh auth status 2>&1 | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Add-Finding "GitHubAuth" "BLOCK" "gh CLI 未登录或凭据已过期" "请老板先执行 gh auth login 恢复凭据后再开工。"
            } else {
                Add-Finding "GitHubAuth" "OK" "gh CLI 凭据有效" ""
            }
        }
    }
}

$hasBlock = @($findings | Where-Object { $_.level -eq "BLOCK" }).Count -gt 0
$hasWarn  = @($findings | Where-Object { $_.level -eq "WARN" }).Count -gt 0
$status = if ($hasBlock) { "BLOCKED" } elseif ($hasWarn) { "NEEDS_OWNER_CLEANUP" } else { "PASS" }

if ($Json) {
    [PSCustomObject]@{
        project   = $projectName
        repoRoot  = $repoRoot
        timestamp = (Get-Date).ToString("o")
        status    = $status
        findings  = $findings
    } | ConvertTo-Json -Depth 5
} else {
    Write-Output "=== PREFLIGHT ENV CHECK (${projectName}) :: ${status} ==="
    foreach ($f in $findings) {
        Write-Output ("[{0,-5}] {1,-14} {2}" -f $f.level, $f.area, $f.summary)
        if ($f.action) {
            Write-Output ("        -> 建议动作: {0}" -f $f.action)
        }
    }
    if ($status -eq "PASS") {
        Write-Output "结论：研发环境清爽健康，可直接进入 Spec 编码派发。"
    } else {
        Write-Output "结论：命中环境清理/恢复项（${status}），请先停下交由老板确认处理并复检转绿后再开始 coding。"
    }
}

if ($hasBlock) { exit 2 }
if ($hasWarn)  { exit 1 }
exit 0
