# 以管理员身份重启 ok-Etheria（游戏是 High 完整性，点击必须同级）
$rt = 'D:\SoftWare\basicSoftWare\ok-Etheria-runtime'
$log = Join-Path $rt 'restart.log'
function Write-Log($msg) { "$(Get-Date -Format 'HH:mm:ss') $msg" | Out-File -FilePath $log -Append -Encoding utf8 }

try {
    $procs = Get-Process pythonw, python -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -like '*ok-Etheria*' }
    foreach ($p in $procs) { Write-Log ("stop " + $p.Id + " " + $p.MainWindowTitle); Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
} catch { Write-Log ("stop failed: " + $_.Exception.Message) }

Start-Sleep -Seconds 3

try {
    $exe = Join-Path $rt '.venv\Scripts\pythonw.exe'
    $script = Join-Path $rt 'run.py'
    Write-Log ("start " + $exe)
    $p = Start-Process -FilePath $exe -ArgumentList @($script, 'gui') -WorkingDirectory $rt -PassThru
    Write-Log ("pid " + $p.Id)
} catch { Write-Log ("start failed: " + $_.Exception.Message) }
