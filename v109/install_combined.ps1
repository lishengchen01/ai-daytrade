# Run from a separately extracted, reviewed V1.09.0 checkout, as the existing Windows owner.
# Never overwrites old code, credentials, push subscriptions, or trading approvals.
param([ValidateSet('Install','Rollback')][string]$Mode='Install')
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$task='AI-Daytrade-V108-Shadow'
$backup=Join-Path $root 'previous-scanner-action.json'
$heartbeat=Join-Path $env:USERPROFILE '.ai-daytrade-private\shadow-v108-status.json'
$entry=Join-Path $root 'v108\start_hidden.py'
$tw=[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTimeOffset]::Now,'Taipei Standard Time')
if($tw.TimeOfDay -ge [TimeSpan]::FromHours(8.5) -and $tw.TimeOfDay -lt [TimeSpan]::FromHours(14)){throw 'Use only outside trading hours (before 08:30 or after 14:00 TW).'}
function CurrentTask { Get-ScheduledTask -TaskName $task -TaskPath '\' }
function ScannerProcesses { @(Get-CimInstance Win32_Process | Where-Object {$_.Name -match '^python.*\.exe$' -and $_.CommandLine -match 'v108[\\/]start_hidden\.py'}) }
function ScannerCount { @(ScannerProcesses).Count }
function StopScanner {
    if((CurrentTask).State -eq 'Running'){Stop-ScheduledTask -TaskName $task -TaskPath '\'}
    for($i=0;$i -lt 30;$i++){
        if((CurrentTask).State -ne 'Running' -and (ScannerCount) -eq 0){return}
        Start-Sleep -Seconds 1
    }
    throw 'Previous scanner has not stopped; do not start another process.'
}
function SetAction($a){
    $params=@{Execute=$a.Execute;Argument=$a.Arguments}
    if($a.WorkingDirectory){$params.WorkingDirectory=$a.WorkingDirectory}
    $new=New-ScheduledTaskAction @params
    Set-ScheduledTask -TaskName $task -TaskPath '\' -Action $new | Out-Null
}
function CheckHeartbeat($version,$since){
    for($i=0;$i -lt 45;$i++){
        try{
            $h=Get-Content -Encoding UTF8 $heartbeat | ConvertFrom-Json
            if((CurrentTask).State -eq 'Running' -and $h.version -eq $version -and $h.status -eq 'outside_session' -and [DateTimeOffset]::Parse($h.checked_at) -ge $since){return}
        }catch{}
        Start-Sleep -Seconds 1
    }
    throw 'No new outside-session heartbeat; inspect local task.'
}
$t=CurrentTask
$principal=$t.Principal.UserId
try{
    $sid=if($principal -match '^S-1-'){ $principal }else{(New-Object Security.Principal.NTAccount($principal)).Translate([Security.Principal.SecurityIdentifier]).Value}
}catch{throw 'Cannot verify task owner; use the original Windows login.'}
if($sid -ne [Security.Principal.WindowsIdentity]::GetCurrent().User.Value){throw 'Use the original Windows owner login.'}
if(@($t.Actions).Count -ne 1){throw 'Unexpected task action count.'}
if($Mode -eq 'Rollback'){
    if(!(Test-Path -LiteralPath $backup)){throw 'No saved previous action.'}
    $old=Get-Content -Encoding UTF8 $backup | ConvertFrom-Json
    if((Read-Host 'Restore previous scanner action? Type ROLLBACK') -ne 'ROLLBACK'){return}
    StopScanner
    SetAction $old
    $since=[DateTimeOffset]::Now.AddSeconds(-1)
    Start-ScheduledTask -TaskName $task -TaskPath '\'
    CheckHeartbeat 'V1.08.2-shadow' $since
    Write-Host 'Previous scanner restored. No private config changed.'
    return
}
if(Test-Path -LiteralPath $backup){throw 'Backup already exists; do not overwrite it.'}
if($t.State -ne 'Running'){throw 'Existing scanner is not running; inspect before upgrading.'}
$old=$t.Actions[0]
$oldEntry=$old.Arguments.Trim('"')
$exe=$old.Execute.Trim('"')
if($oldEntry -notmatch '[\\/]v108[\\/]start_hidden\.py$' -or !(Test-Path -LiteralPath $oldEntry) -or $oldEntry -eq $entry -or !(Test-Path -LiteralPath $exe)){throw 'Unexpected existing scanner path.'}
if(!(Test-Path -LiteralPath $entry)){throw 'New scanner entry missing.'}
$py=Join-Path (Split-Path -Parent $exe) 'python.exe'
if(!(Test-Path -LiteralPath $py)){throw 'Existing Python interpreter missing.'}
$h=Get-Content -Encoding UTF8 $heartbeat | ConvertFrom-Json
$age=([DateTimeOffset]::Now-[DateTimeOffset]::Parse($h.checked_at)).TotalSeconds
if($h.version -ne 'V1.08.2-shadow' -or $h.status -ne 'outside_session' -or $age -lt 0 -or $age -gt 660){throw 'Existing scanner heartbeat not verified.'}
$scannerCount=ScannerCount
if($scannerCount -ne 1){throw "Expected exactly one scanner process; detected $scannerCount."}
Push-Location $root
try{
    & $py -m unittest v109.test_combined_runtime v109.test_standing_authorization v109.test_m1_runtime v109.test_m1_budget_pacing v109.test_etf_live_observation v109.test_parallel_missed_opportunity v109.test_scanner_coverage_candidate v108.test_shadow v108.test_local_dispatch v108.test_manage_private_alerts v109.test_manage_standing v1071.test_backend v1071.test_audit_live -v
    if($LASTEXITCODE -ne 0){throw 'Offline tests failed; old scanner left running.'}
}finally{Pop-Location}
if((Read-Host 'Switch existing scanner to V1.09.0? Type INSTALL') -ne 'INSTALL'){return}
[IO.File]::WriteAllText($backup,(@{Execute=$old.Execute;Arguments=$old.Arguments;WorkingDirectory=$old.WorkingDirectory} | ConvertTo-Json),[Text.UTF8Encoding]::new($false))
$stopped=$false
$changed=$false
try{
    StopScanner
    $stopped=$true
    $changed=$true
    SetAction @{Execute=$exe;Arguments=('"'+$entry+'"');WorkingDirectory=$root}
    $since=[DateTimeOffset]::Now.AddSeconds(-1)
    Start-ScheduledTask -TaskName $task -TaskPath '\'
    CheckHeartbeat 'V1.09.0-shadow' $since
    Push-Location $root
    try{
        & $py -c "from v108.manage_private_alerts import verify_local_readiness,status; verify_local_readiness(); assert status()['enabled']; print('Private sole-device preflight passed')"
        if($LASTEXITCODE -ne 0){throw 'Private status check failed.'}
    }finally{Pop-Location}
    Write-Host 'V1.09.0 installed. Standing M1 still requires separate local ENABLE.'
}catch{
    Write-Warning 'Upgrade failed; restoring previous action if safe.'
    if($changed){
        StopScanner
        SetAction $old
    }
    if($stopped -and (ScannerCount) -eq 0){
        $since=[DateTimeOffset]::Now.AddSeconds(-1)
        Start-ScheduledTask -TaskName $task -TaskPath '\'
        CheckHeartbeat 'V1.08.2-shadow' $since
        Write-Host 'Previous scanner restored.'
    }
    throw
}
