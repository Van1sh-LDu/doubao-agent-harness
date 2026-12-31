#requires -Version 5.1
<#
  生成 Windows 安装包：dist\AgentHarness-Setup-win64.exe
  需要先运行 build.ps1 -Deploy 生成根目录两个 exe，并安装 Inno Setup 6（ISCC.exe）。
  用法：
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_installer.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_installer.ps1 -Iscc "C:\Path\To\ISCC.exe"
#>
param(
    [string]$Iscc = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Dist = Join-Path $Root "dist"
$Iss = Join-Path $Root "installer\AgentHarness.iss"
$Out = Join-Path $Dist "AgentHarness-Setup-win64.exe"

if (-not $Iscc) {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )
    $cmd = Get-Command iscc.exe -ErrorAction SilentlyContinue
    if ($cmd) { $candidates += $cmd.Source }
    $Iscc = $candidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
}
if (-not $Iscc -or -not (Test-Path -LiteralPath $Iscc)) {
    throw "未找到 Inno Setup 6（ISCC.exe），请先安装 Inno Setup 6 或通过 -Iscc 指定路径"
}

$required = @(
    (Join-Path $Root "实时 agent 旁路输入工具.exe"),
    (Join-Path $Root "side_agent_poll.exe"),
    (Join-Path $Root "README.md"),
    (Join-Path $Root "LICENSE"),
    (Join-Path $Root "THIRD_PARTY_NOTICES.md"),
    $Iss,
    (Join-Path $Root "installer\ChineseSimplified.isl")
)
foreach ($f in $required) {
    if (-not (Test-Path -LiteralPath $f)) { throw "缺少安装包输入文件：$f" }
}
New-Item -ItemType Directory -Force -Path $Dist | Out-Null
if (Test-Path -LiteralPath $Out) { Remove-Item -LiteralPath $Out -Force }

& $Iscc /Q "/DProjectRoot=$Root" "/DOutputDir=$Dist" $Iss
if ($LASTEXITCODE -ne 0) { throw "ISCC 编译安装包失败，退出码 $LASTEXITCODE" }
if (-not (Test-Path -LiteralPath $Out)) { throw "未生成安装包：$Out" }
$f = Get-Item -LiteralPath $Out
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Out).Hash
Write-Host ("OK  {0}  {1:N0} bytes  SHA256={2}" -f $f.Name, $f.Length, $hash)
