<# 以端口、进程号和命令行核对本项目启动的课程服务。 #>
$ErrorActionPreference = 'Stop'

function Stop-CourseListener {
    <# 从 Name 对应的记录核实启动进程，按 Port 和 CommandPattern 确认要关闭的服务。 #>
    param([string]$Name, [int]$Port, [string]$CommandPattern)
    $file = Join-Path $PSScriptRoot ".local\$Name.pid"
    if (-not (Test-Path -LiteralPath $file)) { return }
    $owner = [int](Get-Content -LiteralPath $file -Raw)
    $listeners = @(Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object { $_.LocalPort -eq $Port -and $_.LocalAddress -eq '127.0.0.1' })
    if ($listeners.Count -eq 0) { return }
    if ($listeners.Count -ne 1) { throw "Ambiguous listener on port $Port" }
    $processId = $listeners[0].OwningProcess
    $listener = Get-CimInstance Win32_Process -Filter "ProcessId=$processId"
    $starter = Get-CimInstance Win32_Process -Filter "ProcessId=$owner"
    if (-not $starter -or -not $listener -or ($processId -ne $owner -and $listener.ParentProcessId -ne $owner) -or
        $listener.CommandLine -notmatch $CommandPattern -or $starter.CommandLine -notmatch $CommandPattern) {
        throw "Port $Port is not owned by the course launcher. No action taken."
    }
    Stop-Process -Id $processId -ErrorAction Stop
    Wait-Process -Id $processId -Timeout 8 -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $file
    Write-Output "Stopped $Name on 127.0.0.1:$Port"
}

Stop-CourseListener -Name ui -Port 5188 -CommandPattern 'vite/bin/vite\.js --mode course --host 127\.0\.0\.1 --port 5188 --strictPort\s*$'
Stop-CourseListener -Name api -Port 8018 -CommandPattern '-m uvicorn main:app --host 127\.0\.0\.1 --port 8018\s*$'
