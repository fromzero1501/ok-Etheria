# 把游戏窗口从「最前端/置顶」撤下来（不关游戏）。
# 需要管理员权限（游戏是提权进程，普通权限动它的窗口会报 拒绝访问 5）。
# 用法（普通窗口里）：
#   Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','D:\工作\DSH\伊瑟自动化\ok-Etheria\tools\unfront-game.ps1'
$log = Join-Path $PSScriptRoot 'unfront-game.log'
try { Start-Transcript -Path $log -Append -Force | Out-Null } catch { }
try {
    Add-Type -Namespace W -Name U -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr a, int x, int y, int cx, int cy, uint f);
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int i);
'@

    $procName = 'GameUE_cpp-Win64-Shipping'
    $targets = @(Get-Process -Name $procName -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 })
    Write-Host ("找到 {0} 个 {1} 主窗口" -f $targets.Count, $procName)
    if ($targets.Count -eq 0) { throw "没找到 $procName 的主窗口" }

    $NOTOPMOST = [IntPtr](-2)
    $BOTTOM = [IntPtr](1)
    $flags = 0x0002 -bor 0x0001 -bor 0x0010   # NOMOVE | NOSIZE | NOACTIVATE

    foreach ($p in $targets) {
        $h = [IntPtr]$p.MainWindowHandle
        $ex = [W.U]::GetWindowLong($h, -20)   # GWL_EXSTYLE
        Write-Host ("hwnd={0} 置顶={1} 前台={2}" -f $h, [bool]($ex -band 0x0008), ([W.U]::GetForegroundWindow() -eq $h))
        $ok1 = [W.U]::SetWindowPos($h, $NOTOPMOST, 0, 0, 0, 0, $flags)
        $ok2 = [W.U]::SetWindowPos($h, $BOTTOM, 0, 0, 0, 0, $flags)
        Start-Sleep -Milliseconds 250
        $ex2 = [W.U]::GetWindowLong($h, -20)
        Write-Host ("  SetWindowPos: {0}/{1} → 置顶={2} 前台={3}" -f $ok1, $ok2, [bool]($ex2 -band 0x0008), ([W.U]::GetForegroundWindow() -eq $h))
    }
    Write-Host '完成：已取消置顶并压到下层（游戏没关）'
}
catch {
    Write-Host ("出错：" + $_.Exception.Message)
}
finally {
    try { Stop-Transcript | Out-Null } catch { }
}
