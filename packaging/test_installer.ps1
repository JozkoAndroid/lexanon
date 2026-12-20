# Real install test on a clean Windows machine (run by .github/workflows/build-windows.yml):
# install -> install again (update path) -> self-test of the installed app -> open the window
# -> uninstall, then check that nothing is left behind.
$ErrorActionPreference = 'Stop'
$setup = (Get-ChildItem dist\Lexanon-*-setup.exe | Select-Object -First 1).FullName
$version = python -c "import lexanon; print(lexanon.__version__)"
$app = Join-Path $env:ProgramFiles 'Lexanon'
$exe = Join-Path $app 'Lexanon.exe'
$key = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{5B7E2C41-9D3A-4F6B-8E21-7A4C0D9F3B65}_is1'
$rule = 'Lexanon (bez internetu)'
$data = Join-Path $env:APPDATA 'Lexanon'
$links = @("$env:ProgramData\Microsoft\Windows\Start Menu\Programs\Lexanon.lnk", "$env:PUBLIC\Desktop\Lexanon.lnk")

function Check($ok, $what) { if ($ok) { Write-Host "ok    $what" } else { throw "FAIL  $what" } }
function Rules { @(Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue) }

function Install($label) {
    $p = Start-Process $setup -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/TASKS=desktopicon', "/LOG=$PWD\install-$label.log" -Wait -PassThru
    Check ($p.ExitCode -eq 0) "${label}: setup finished (exit 0)"
    Check (Test-Path $exe) "${label}: Lexanon.exe in Program Files"
    $r = Rules
    Check ($r.Count -eq 2) "${label}: exactly 2 firewall rules (in + out), found $($r.Count)"
    foreach ($x in $r) {
        $prog = ($x | Get-NetFirewallApplicationFilter).Program
        Check (($x.Action -eq 'Block') -and ($prog -eq $exe)) "${label}: firewall rule $($x.Direction) blocks $prog"
    }
    $reg = Get-ItemProperty $key
    Check (($reg.DisplayName -eq 'Lexanon') -and ($reg.DisplayVersion -eq $version)) "${label}: listed in Installed apps as Lexanon $($reg.DisplayVersion)"
    foreach ($l in $links) { Check (Test-Path $l) "${label}: shortcut $l" }
}

Install 'install'
Install 'update'

$p = Start-Process $exe -ArgumentList '--selftest', "$PWD\selftest-installed.json" -Wait -PassThru
Get-Content selftest-installed.json
Check ($p.ExitCode -eq 0) 'installed app: self-test passed'

# open the real window: it must start the WebView2 browser and hold the "running" mutex
$p = Start-Process $exe -PassThru
$web = $null
for ($i = 0; $i -lt 60 -and -not $web; $i++) {
    Start-Sleep -Seconds 1
    $web = Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'" | Where-Object ParentProcessId -eq $p.Id
}
Check (-not $p.HasExited) 'window: Lexanon.exe still running'
Check ($null -ne $web) 'window: WebView2 started inside Lexanon'
$m = $null
Check ([System.Threading.Mutex]::TryOpenExisting('LexanonRunning', [ref]$m)) 'window: "running" mutex present (setup/uninstall will ask to close Lexanon)'
$m.Dispose()
Start-Sleep -Seconds 3
$log = Join-Path $data 'lexanon.log'
if (Test-Path $log) { Get-Content $log }
Check (-not ((Test-Path $log) -and (Select-String -Path $log -Pattern 'Traceback|ERROR' -Quiet))) 'window: no errors in lexanon.log'
taskkill /PID $p.Id /T /F | Out-Null
Start-Sleep -Seconds 3
Check (Test-Path $data) 'user data folder exists before uninstall'

$u = (Get-ItemProperty $key).UninstallString.Trim('"')
Start-Process $u -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=$PWD\uninstall.log" -Wait | Out-Null
# the uninstaller hands over to a copy of itself in %TEMP%: wait until it has finished
for ($i = 0; $i -lt 120 -and ((Test-Path $key) -or (Test-Path $app)); $i++) { Start-Sleep -Seconds 1 }
Start-Sleep -Seconds 5

Check (-not (Test-Path $key)) 'uninstall: removed from Installed apps'
Check (-not (Test-Path $app)) 'uninstall: program folder deleted'
Check ((Rules).Count -eq 0) 'uninstall: firewall rules deleted'
foreach ($l in $links) { Check (-not (Test-Path $l)) "uninstall: shortcut $l deleted" }
Check (-not (Test-Path $data)) 'uninstall: settings, log and restore keys deleted'
Write-Host 'Install, update, run and uninstall: all checks passed.'
