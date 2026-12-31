#requires -Version 5.1
<#
  可复现打包脚本：构建 side_agent_poll.exe 与 实时 agent 旁路输入工具.exe
  用法：
    powershell -ExecutionPolicy Bypass -File .\build.ps1 -Python "C:\Python312\python.exe"
    powershell -ExecutionPolicy Bypass -File .\build.ps1 -Python "C:\Python312\python.exe" -Deploy
  产物输出到 .\dist\；加 -Deploy 时同时复制到项目根目录（正在运行的旧 exe 需先退出）。
#>
param(
    [string]$Python = "",
    [switch]$Deploy
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $Root

if (-not $Python) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $Python = $cmd.Source }
}
if (-not $Python -or -not (Test-Path -LiteralPath $Python)) {
    throw "未找到 Python，请通过 -Python 指定 python.exe"
}
& $Python -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) { throw "当前 Python 未安装 PyInstaller（pip install pyinstaller）" }

if (-not (Test-Path -LiteralPath (Join-Path $Root "WinRtSpeech.exe"))) {
    $csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    if (Test-Path -LiteralPath $csc) {
        & $csc /nologo /target:exe /out:"$(Join-Path $Root 'WinRtSpeech.exe')" /r:System.Speech.dll "$(Join-Path $Root 'WinRtSpeech.cs')"
        if ($LASTEXITCODE -ne 0) { throw "WinRtSpeech.cs 编译失败" }
    }
}

$build = Join-Path $env:TEMP ("sidepanel_build_" + [guid]::NewGuid().ToString("N").Substring(0, 8))
$dist = Join-Path $Root "dist"
New-Item -ItemType Directory -Force -Path $dist, $build | Out-Null
$work = Join-Path $build "work"
$common = @("--noconfirm", "--clean", "--onefile", "--distpath", $dist, "--workpath", $work)

Write-Host "[1/2] 打包 side_agent_poll.exe ..."
& $Python -m PyInstaller @common --console --name "side_agent_poll" `
    --specpath (Join-Path $build "spec_poll") --paths $Root `
    --hidden-import harness_core "$(Join-Path $Root 'side_agent_poll.py')"
if ($LASTEXITCODE -ne 0) { throw "side_agent_poll 打包失败" }

Write-Host "[2/2] 打包 实时 agent 旁路输入工具.exe ..."
$panelArgs = @(
    $common
    "--windowed"
    "--name", "实时 agent 旁路输入工具"
    "--specpath", (Join-Path $build "spec_panel")
    "--paths", $Root
    "--icon", (Join-Path $Root "app_icon.ico")
    "--add-data", "$(Join-Path $Root 'app_icon.ico');."
    "--add-data", "$(Join-Path $Root 'side_skills');side_skills"
    "--add-data", "$(Join-Path $Root 'WinRtSpeech.exe');."
    "--hidden-import", "harness_core"
    "--hidden-import", "skill_router"
    "--hidden-import", "PIL.Image"
    "--hidden-import", "PIL.ImageGrab"
    "--hidden-import", "PIL.ImageDraw"
    "--hidden-import", "PIL.ImageFilter"
    "--hidden-import", "PIL.ImageTk"
    "--hidden-import", "PIL._tkinter_finder"
    "$(Join-Path $Root 'side_panel.py')"
)
& $Python -m PyInstaller @panelArgs
if ($LASTEXITCODE -ne 0) { throw "side_panel 打包失败" }

Remove-Item -LiteralPath $build -Recurse -Force -ErrorAction SilentlyContinue

$poller = Join-Path $dist "side_agent_poll.exe"
$panel = Join-Path $dist "实时 agent 旁路输入工具.exe"
foreach ($p in @($poller, $panel)) {
    if (-not (Test-Path -LiteralPath $p)) { throw "缺少打包产物：$p" }
    $f = Get-Item -LiteralPath $p
    Write-Host ("  OK  {0}  {1:N0} bytes" -f $f.Name, $f.Length)
}
if ($Deploy) {
    Copy-Item -LiteralPath $poller -Destination (Join-Path $Root "side_agent_poll.exe") -Force
    Copy-Item -LiteralPath $panel -Destination (Join-Path $Root "实时 agent 旁路输入工具.exe") -Force
    Write-Host "已部署到项目根目录"
}
