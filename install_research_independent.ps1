# Independent collector installer. Does not modify the scanner task or trading settings.
param([ValidateSet('Install','Check','Rollback')][string]$Mode='Check')
$ErrorActionPreference='Stop'
$root=$PSScriptRoot
$task='AI-Daytrade-V109-Research'
$scanner='AI-Daytrade-V108-Shadow'
$entry=Join-Path $root 'v109_research.py'
$backup=Join-Path $root 'previous-research-task.json'
$private=Join-Path $env:USERPROFILE '.ai-daytrade-private'
$tw=[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTimeOffset]::Now,'Taipei Standard Time')
function AssertOwner($t){
    $id=$t.Principal.UserId
    $sid=if($id -match '^S-1-'){$id}else{(New-Object Security.Principal.NTAccount($id)).Translate([Security.Principal.SecurityIdentifier]).Value}
    if($sid -ne [Security.Principal.WindowsIdentity]::GetCurrent().User.Value){throw 'Use the original Windows owner login.'}
}
function ResearchTask {
    Get-ScheduledTask -TaskName $task -TaskPath '\' -ErrorAction SilentlyContinue
}
function SetAction($a){
    $p=@{Execute=$a.Execute;Argument=$a.Arguments}
    if($a.WorkingDirectory){$p.WorkingDirectory=$a.WorkingDirectory}
    Set-ScheduledTask -TaskName $task -TaskPath '\' -Action (New-ScheduledTaskAction @p) | Out-Null
}
$t=Get-ScheduledTask -TaskName $scanner -TaskPath '\'
AssertOwner $t
if(@($t.Actions).Count -ne 1){throw 'Unexpected scanner action.'}
$a=$t.Actions[0]
$scannerEntry=$a.Arguments.Trim('"')
$exe=$a.Execute.Trim('"')
if($scannerEntry -notmatch '[\\/]v108[\\/]start_hidden\.py$' -or !(Test-Path -LiteralPath $scannerEntry) -or !(Test-Path -LiteralPath $exe)){throw 'Unexpected scanner path.'}
$py=Join-Path (Split-Path -Parent $exe) 'python.exe'
$pyw=Join-Path (Split-Path -Parent $exe) 'pythonw.exe'
if(!(Test-Path -LiteralPath $py) -or !(Test-Path -LiteralPath $pyw)){throw 'Existing Python interpreter missing.'}
$h=Get-Content -Encoding UTF8 (Join-Path $private 'shadow-v108-status.json') | ConvertFrom-Json
if($h.version -ne 'V1.09.0-shadow'){throw 'Expected V1.09.0 scanner heartbeat.'}
$old=ResearchTask
if($old){
    AssertOwner $old
    if(@($old.Actions).Count -ne 1 -or $old.Actions[0].Arguments -notmatch '^(?:-B\s+)?(?:"[^"]*[\\/]v109_research\.py"|[^\s"]*[\\/]v109_research\.py)\s+run){throw 'Unexpected existing research task; inspect manually.'}
    if($old.Actions[0].Execute.Trim('"') -notmatch '[\\/]pythonw?\.exe -and $Mode -ne 'Check'){throw 'Research task currently running; no changes made.'}
}
Write-Host ('SCANNER_VERSION='+$h.version)
Write-Host ('RESEARCH_TASK_EXISTS='+[bool]$old)
if($Mode -eq 'Check'){
    & $py -B $entry selftest
    if($LASTEXITCODE -ne 0){throw 'Collector selftest failed.'}
    Push-Location $root
    try{& $py -B -m unittest test_research_feedback -v;if($LASTEXITCODE -ne 0){throw 'Research tests failed.'}}finally{Pop-Location}
    & $py -B $entry local-review
    if($LASTEXITCODE -ne 0){throw 'Local review failed.'}
    return
}
if($tw.TimeOfDay -ge [TimeSpan]::FromHours(8.5) -and $tw.TimeOfDay -lt [TimeSpan]::FromHours(14)){throw 'Install or rollback outside 08:30-14:00 Taiwan time only.'}
if($Mode -eq 'Rollback'){
    if(!(Test-Path -LiteralPath $backup)){throw 'No saved research task state.'}
    $b=Get-Content -Encoding UTF8 $backup | ConvertFrom-Json
    if(!$old -or $old.Actions[0].Arguments -ne ('-B "'+$entry+'" run')){throw 'Current action does not match this release.'}
    if((Read-Host 'Restore previous research task only? Type ROLLBACK') -ne 'ROLLBACK'){return}
    if($b.existed){SetAction $b.action}else{Unregister-ScheduledTask -TaskName $task -TaskPath '\' -Confirm:$false}
    Write-Host 'RESEARCH_ROLLBACK_OK'
    return
}
if(Test-Path -LiteralPath $backup){throw 'Backup already exists; do not overwrite.'}
& $py -B $entry selftest
if($LASTEXITCODE -ne 0){throw 'Collector selftest failed.'}
Push-Location $root
try{& $py -B -m unittest test_research_feedback -v;if($LASTEXITCODE -ne 0){throw 'Research tests failed.'}}finally{Pop-Location}
if((Read-Host 'Install research collector only? Existing health metadata Drive sync remains enabled. Type INSTALL') -ne 'INSTALL'){return}
$prev=$null
if($old){$prev=@{Execute=$old.Actions[0].Execute;Arguments=$old.Actions[0].Arguments;WorkingDirectory=$old.Actions[0].WorkingDirectory}}
[IO.File]::WriteAllText($backup,(@{existed=[bool]$old;action=$prev}|ConvertTo-Json -Depth 5),[Text.UTF8Encoding]::new($false))
$new=@{Execute=$pyw;Arguments=('-B "'+$entry+'" run');WorkingDirectory=$root}
$changed=$false
try{
    $current=ResearchTask
    if($current -and $current.State -eq 'Running'){throw 'Research task started during preflight.'}
    if([bool]$current -ne [bool]$old){throw 'Research task changed during preflight.'}
    if($current -and ($current.Actions[0].Execute -ne $prev.Execute -or $current.Actions[0].Arguments -ne $prev.Arguments)){throw 'Research action changed during preflight.'}
    if($old){
        $changed=$true
        SetAction $new
    }else{
        $action=New-ScheduledTaskAction -Execute $pyw -Argument $new.Arguments -WorkingDirectory $root
        $trigger=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15)
        $principal=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
        $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
        Register-ScheduledTask -TaskName $task -TaskPath '\' -Action $action -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
        $changed=$true
    }
    # Run only the collector; does not use the market API or dispatch.
    Start-ScheduledTask -TaskName $task -TaskPath '\'
    Write-Host 'RESEARCH_TASK_REGISTERED; runtime heartbeat must be verified separately.'
}catch{
    if($changed){
        $c=ResearchTask
        if($c -and $c.State -eq 'Running'){Stop-ScheduledTask -TaskName $task -TaskPath '\'}
        if($old){SetAction $prev}else{Unregister-ScheduledTask -TaskName $task -TaskPath '\' -Confirm:$false}
    }
    throw
}
){throw 'Unexpected existing research task; inspect manually.'}
    if($old.State -eq 'Running' -and $Mode -ne 'Check'){throw 'Research task currently running; no changes made.'}
}
Write-Host ('SCANNER_VERSION='+$h.version)
Write-Host ('RESEARCH_TASK_EXISTS='+[bool]$old)
if($Mode -eq 'Check'){
    & $py -B $entry selftest
    if($LASTEXITCODE -ne 0){throw 'Collector selftest failed.'}
    Push-Location $root
    try{& $py -B -m unittest test_research_feedback -v;if($LASTEXITCODE -ne 0){throw 'Research tests failed.'}}finally{Pop-Location}
    & $py -B $entry local-review
    if($LASTEXITCODE -ne 0){throw 'Local review failed.'}
    return
}
if($tw.TimeOfDay -ge [TimeSpan]::FromHours(8.5) -and $tw.TimeOfDay -lt [TimeSpan]::FromHours(14)){throw 'Install or rollback outside 08:30-14:00 Taiwan time only.'}
if($Mode -eq 'Rollback'){
    if(!(Test-Path -LiteralPath $backup)){throw 'No saved research task state.'}
    $b=Get-Content -Encoding UTF8 $backup | ConvertFrom-Json
    if(!$old -or $old.Actions[0].Arguments -ne ('-B "'+$entry+'" run')){throw 'Current action does not match this release.'}
    if((Read-Host 'Restore previous research task only? Type ROLLBACK') -ne 'ROLLBACK'){return}
    if($b.existed){SetAction $b.action}else{Unregister-ScheduledTask -TaskName $task -TaskPath '\' -Confirm:$false}
    Write-Host 'RESEARCH_ROLLBACK_OK'
    return
}
if(Test-Path -LiteralPath $backup){throw 'Backup already exists; do not overwrite.'}
& $py -B $entry selftest
if($LASTEXITCODE -ne 0){throw 'Collector selftest failed.'}
Push-Location $root
try{& $py -B -m unittest test_research_feedback -v;if($LASTEXITCODE -ne 0){throw 'Research tests failed.'}}finally{Pop-Location}
if((Read-Host 'Install research collector only? Existing health metadata Drive sync remains enabled. Type INSTALL') -ne 'INSTALL'){return}
$prev=$null
if($old){$prev=@{Execute=$old.Actions[0].Execute;Arguments=$old.Actions[0].Arguments;WorkingDirectory=$old.Actions[0].WorkingDirectory}}
[IO.File]::WriteAllText($backup,(@{existed=[bool]$old;action=$prev}|ConvertTo-Json -Depth 5),[Text.UTF8Encoding]::new($false))
$new=@{Execute=$pyw;Arguments=('-B "'+$entry+'" run');WorkingDirectory=$root}
$changed=$false
try{
    $current=ResearchTask
    if($current -and $current.State -eq 'Running'){throw 'Research task started during preflight.'}
    if([bool]$current -ne [bool]$old){throw 'Research task changed during preflight.'}
    if($current -and ($current.Actions[0].Execute -ne $prev.Execute -or $current.Actions[0].Arguments -ne $prev.Arguments)){throw 'Research action changed during preflight.'}
    if($old){
        SetAction $new
        $changed=$true
    }else{
        $action=New-ScheduledTaskAction -Execute $pyw -Argument $new.Arguments -WorkingDirectory $root
        $trigger=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15)
        $principal=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
        $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
        Register-ScheduledTask -TaskName $task -TaskPath '\' -Action $action -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
        $changed=$true
    }
    # Run only the collector; does not use the market API or dispatch.
    Start-ScheduledTask -TaskName $task -TaskPath '\'
    Write-Host 'RESEARCH_TASK_REGISTERED; runtime heartbeat must be verified separately.'
}catch{
    if($changed){
        $c=ResearchTask
        if($c -and $c.State -eq 'Running'){Stop-ScheduledTask -TaskName $task -TaskPath '\'}
        if($old){SetAction $prev}else{Unregister-ScheduledTask -TaskName $task -TaskPath '\' -Confirm:$false}
    }
    throw
}
){throw 'Unexpected research interpreter.'}
    if($old.State -eq 'Running' -and $Mode -ne 'Check'){throw 'Research task currently running; no changes made.'}
}
Write-Host ('SCANNER_VERSION='+$h.version)
Write-Host ('RESEARCH_TASK_EXISTS='+[bool]$old)
if($Mode -eq 'Check'){
    & $py -B $entry selftest
    if($LASTEXITCODE -ne 0){throw 'Collector selftest failed.'}
    Push-Location $root
    try{& $py -B -m unittest test_research_feedback -v;if($LASTEXITCODE -ne 0){throw 'Research tests failed.'}}finally{Pop-Location}
    & $py -B $entry local-review
    if($LASTEXITCODE -ne 0){throw 'Local review failed.'}
    return
}
if($tw.TimeOfDay -ge [TimeSpan]::FromHours(8.5) -and $tw.TimeOfDay -lt [TimeSpan]::FromHours(14)){throw 'Install or rollback outside 08:30-14:00 Taiwan time only.'}
if($Mode -eq 'Rollback'){
    if(!(Test-Path -LiteralPath $backup)){throw 'No saved research task state.'}
    $b=Get-Content -Encoding UTF8 $backup | ConvertFrom-Json
    if(!$old -or $old.Actions[0].Arguments -ne ('-B "'+$entry+'" run')){throw 'Current action does not match this release.'}
    if((Read-Host 'Restore previous research task only? Type ROLLBACK') -ne 'ROLLBACK'){return}
    if($b.existed){SetAction $b.action}else{Unregister-ScheduledTask -TaskName $task -TaskPath '\' -Confirm:$false}
    Write-Host 'RESEARCH_ROLLBACK_OK'
    return
}
if(Test-Path -LiteralPath $backup){throw 'Backup already exists; do not overwrite.'}
& $py -B $entry selftest
if($LASTEXITCODE -ne 0){throw 'Collector selftest failed.'}
Push-Location $root
try{& $py -B -m unittest test_research_feedback -v;if($LASTEXITCODE -ne 0){throw 'Research tests failed.'}}finally{Pop-Location}
if((Read-Host 'Install research collector only? Existing health metadata Drive sync remains enabled. Type INSTALL') -ne 'INSTALL'){return}
$prev=$null
if($old){$prev=@{Execute=$old.Actions[0].Execute;Arguments=$old.Actions[0].Arguments;WorkingDirectory=$old.Actions[0].WorkingDirectory}}
[IO.File]::WriteAllText($backup,(@{existed=[bool]$old;action=$prev}|ConvertTo-Json -Depth 5),[Text.UTF8Encoding]::new($false))
$new=@{Execute=$pyw;Arguments=('-B "'+$entry+'" run');WorkingDirectory=$root}
$changed=$false
try{
    $current=ResearchTask
    if($current -and $current.State -eq 'Running'){throw 'Research task started during preflight.'}
    if([bool]$current -ne [bool]$old){throw 'Research task changed during preflight.'}
    if($current -and ($current.Actions[0].Execute -ne $prev.Execute -or $current.Actions[0].Arguments -ne $prev.Arguments)){throw 'Research action changed during preflight.'}
    if($old){
        SetAction $new
        $changed=$true
    }else{
        $action=New-ScheduledTaskAction -Execute $pyw -Argument $new.Arguments -WorkingDirectory $root
        $trigger=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15)
        $principal=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
        $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
        Register-ScheduledTask -TaskName $task -TaskPath '\' -Action $action -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
        $changed=$true
    }
    # Run only the collector; does not use the market API or dispatch.
    Start-ScheduledTask -TaskName $task -TaskPath '\'
    Write-Host 'RESEARCH_TASK_REGISTERED; runtime heartbeat must be verified separately.'
}catch{
    if($changed){
        $c=ResearchTask
        if($c -and $c.State -eq 'Running'){Stop-ScheduledTask -TaskName $task -TaskPath '\'}
        if($old){SetAction $prev}else{Unregister-ScheduledTask -TaskName $task -TaskPath '\' -Confirm:$false}
    }
    throw
}
){throw 'Unexpected existing research task; inspect manually.'}
    if($old.State -eq 'Running' -and $Mode -ne 'Check'){throw 'Research task currently running; no changes made.'}
}
Write-Host ('SCANNER_VERSION='+$h.version)
Write-Host ('RESEARCH_TASK_EXISTS='+[bool]$old)
if($Mode -eq 'Check'){
    & $py -B $entry selftest
    if($LASTEXITCODE -ne 0){throw 'Collector selftest failed.'}
    Push-Location $root
    try{& $py -B -m unittest test_research_feedback -v;if($LASTEXITCODE -ne 0){throw 'Research tests failed.'}}finally{Pop-Location}
    & $py -B $entry local-review
    if($LASTEXITCODE -ne 0){throw 'Local review failed.'}
    return
}
if($tw.TimeOfDay -ge [TimeSpan]::FromHours(8.5) -and $tw.TimeOfDay -lt [TimeSpan]::FromHours(14)){throw 'Install or rollback outside 08:30-14:00 Taiwan time only.'}
if($Mode -eq 'Rollback'){
    if(!(Test-Path -LiteralPath $backup)){throw 'No saved research task state.'}
    $b=Get-Content -Encoding UTF8 $backup | ConvertFrom-Json
    if(!$old -or $old.Actions[0].Arguments -ne ('-B "'+$entry+'" run')){throw 'Current action does not match this release.'}
    if((Read-Host 'Restore previous research task only? Type ROLLBACK') -ne 'ROLLBACK'){return}
    if($b.existed){SetAction $b.action}else{Unregister-ScheduledTask -TaskName $task -TaskPath '\' -Confirm:$false}
    Write-Host 'RESEARCH_ROLLBACK_OK'
    return
}
if(Test-Path -LiteralPath $backup){throw 'Backup already exists; do not overwrite.'}
& $py -B $entry selftest
if($LASTEXITCODE -ne 0){throw 'Collector selftest failed.'}
Push-Location $root
try{& $py -B -m unittest test_research_feedback -v;if($LASTEXITCODE -ne 0){throw 'Research tests failed.'}}finally{Pop-Location}
if((Read-Host 'Install research collector only? Existing health metadata Drive sync remains enabled. Type INSTALL') -ne 'INSTALL'){return}
$prev=$null
if($old){$prev=@{Execute=$old.Actions[0].Execute;Arguments=$old.Actions[0].Arguments;WorkingDirectory=$old.Actions[0].WorkingDirectory}}
[IO.File]::WriteAllText($backup,(@{existed=[bool]$old;action=$prev}|ConvertTo-Json -Depth 5),[Text.UTF8Encoding]::new($false))
$new=@{Execute=$pyw;Arguments=('-B "'+$entry+'" run');WorkingDirectory=$root}
$changed=$false
try{
    $current=ResearchTask
    if($current -and $current.State -eq 'Running'){throw 'Research task started during preflight.'}
    if([bool]$current -ne [bool]$old){throw 'Research task changed during preflight.'}
    if($current -and ($current.Actions[0].Execute -ne $prev.Execute -or $current.Actions[0].Arguments -ne $prev.Arguments)){throw 'Research action changed during preflight.'}
    if($old){
        SetAction $new
        $changed=$true
    }else{
        $action=New-ScheduledTaskAction -Execute $pyw -Argument $new.Arguments -WorkingDirectory $root
        $trigger=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15)
        $principal=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
        $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
        Register-ScheduledTask -TaskName $task -TaskPath '\' -Action $action -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
        $changed=$true
    }
    # Run only the collector; does not use the market API or dispatch.
    Start-ScheduledTask -TaskName $task -TaskPath '\'
    Write-Host 'RESEARCH_TASK_REGISTERED; runtime heartbeat must be verified separately.'
}catch{
    if($changed){
        $c=ResearchTask
        if($c -and $c.State -eq 'Running'){Stop-ScheduledTask -TaskName $task -TaskPath '\'}
        if($old){SetAction $prev}else{Unregister-ScheduledTask -TaskName $task -TaskPath '\' -Confirm:$false}
    }
    throw
}
