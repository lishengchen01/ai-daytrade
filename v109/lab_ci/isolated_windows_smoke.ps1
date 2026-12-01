# Synthetic GitHub-hosted Windows runner only. Never run on an owner's PC.
$ErrorActionPreference='Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:RUNNER_OS -ne 'Windows' -or -not $env:RUNNER_TEMP) { throw 'HOSTED WINDOWS CI ONLY' }
$token=[Guid]::NewGuid().ToString('N')
$name='AI-Daytrade-CI-Rehearsal-'+$token
$root=Join-Path $env:RUNNER_TEMP ('daytrade-ci-'+$token)
if (Test-Path -LiteralPath $root) { throw 'UNEXPECTED ROOT' }
if (Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction SilentlyContinue) { throw 'UNEXPECTED TASK' }
$null=New-Item -ItemType Directory -Path $root
$python=(Get-Command python.exe -ErrorAction Stop).Source
$identity=[Security.Principal.WindowsIdentity]::GetCurrent()
$sid=$identity.User.Value
$fixture=Join-Path $root 'fixture.txt'
$worker=Join-Path $root 'worker.py'
$request=Join-Path $root 'request.json'
$reply=Join-Path $root 'reply.json'
$created=$false
$denied=$false
$script:nonce=''
try {
    [IO.File]::WriteAllText($fixture,'synthetic test only',[Text.UTF8Encoding]::new($false))
    $hash=(Get-FileHash -LiteralPath $fixture -Algorithm SHA256).Hash.ToLowerInvariant()
    $workerCode=@'
import ctypes, hashlib, json, os
from pathlib import Path
root = Path(__file__).resolve().parent
req = json.loads((root / "request.json").read_text(encoding="utf-8"))
out = {"nonce": req["nonce"], "admin": bool(ctypes.windll.shell32.IsUserAnAdmin())}
try:
    out.update(status="read", sha256=hashlib.sha256((root/"fixture.txt").read_bytes()).hexdigest())
except PermissionError:
    out.update(status="permission_denied", sha256=None)
tmp = root/"reply.tmp"
tmp.write_text(json.dumps(out), encoding="utf-8")
os.replace(tmp, root/"reply.json")
'@
    [IO.File]::WriteAllText($worker,$workerCode,[Text.UTF8Encoding]::new($false))
    $action=New-ScheduledTaskAction -Execute $python -Argument ('-I -B "'+$worker+'"') -WorkingDirectory $root
    $principal=New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
    $settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $name -TaskPath '\' -Action $action -Principal $principal -Settings $settings | Out-Null
    $created=$true
    $task=Get-ScheduledTask -TaskName $name -TaskPath '\'
    $uid=$task.Principal.UserId
    $actualSid=if($uid -match '^S-1-'){$uid}else{([Security.Principal.NTAccount]::new($uid)).Translate([Security.Principal.SecurityIdentifier]).Value}
    if($actualSid -ne $sid -or $task.Principal.RunLevel -ne 'Limited' -or $task.Settings.MultipleInstances -ne 'IgnoreNew' -or @($task.Actions).Count -ne 1 -or $task.Actions[0].Execute -ne $python -or $task.Actions[0].Arguments -ne ('-I -B "'+$worker+'"')){throw 'TASK READBACK MISMATCH'}
    function Invoke-Fixture([string]$expected) {
        if((Get-ScheduledTask -TaskName $name -TaskPath '\').State -ne 'Ready'){throw 'TASK NOT READY'}
        $script:nonce=[Guid]::NewGuid().ToString('N')
        if(Test-Path -LiteralPath $reply){Remove-Item -LiteralPath $reply}
        [IO.File]::WriteAllText($request,(@{nonce=$script:nonce}|ConvertTo-Json -Compress),[Text.UTF8Encoding]::new($false))
        Start-ScheduledTask -TaskName $name -TaskPath '\'
        $deadline=[DateTime]::UtcNow.AddSeconds(35)
        while([DateTime]::UtcNow -lt $deadline){
            Start-Sleep -Milliseconds 250
            if((Test-Path -LiteralPath $reply) -and (Get-ScheduledTask -TaskName $name -TaskPath '\').State -eq 'Ready'){
                $v=Get-Content -LiteralPath $reply -Raw|ConvertFrom-Json
                if($v.nonce -ne $script:nonce){throw 'FRESH NONCE MISMATCH'}
                if($v.admin -isnot [bool]){throw 'INVALID TOKEN PROBE TYPE'}
                if($v.admin){throw 'RUNNER CHILD TOKEN IS ADMIN; OWNER LIMITED ACCEPTANCE BLOCKED'}
                if($v.status -ne $expected){throw ('FIXTURE READ STATUS MISMATCH: expected '+$expected)}
                if($expected -eq 'read' -and $v.sha256 -ne $hash){throw 'FIXTURE HASH MISMATCH'}
                if($expected -eq 'permission_denied' -and $null -ne $v.sha256){throw 'DENIED PROBE HASH UNEXPECTED'}
                if((Get-ScheduledTaskInfo -TaskName $name -TaskPath '\').LastTaskResult -ne 0){throw 'TASK EXIT NONZERO'}
                Write-Host ('WINDOWS LIMITED FIXTURE PROBE OK: '+$expected)
                return
            }
        }
        $result=(Get-ScheduledTaskInfo -TaskName $name -TaskPath '\').LastTaskResult
        throw ('TASK PROBE NOT VERIFIED; result='+$result)
    }
    Invoke-Fixture 'read'
    & icacls.exe $fixture /deny ('*'+$sid+':(R)')
    if($LASTEXITCODE -ne 0){throw 'SYNTHETIC ACL DENY FAILED'}
    $denied=$true
    Invoke-Fixture 'permission_denied'
    & icacls.exe $fixture /remove:d ('*'+$sid)
    if($LASTEXITCODE -ne 0){throw 'SYNTHETIC ACL RESTORE FAILED'}
    $denied=$false
    Invoke-Fixture 'read'
} finally {
    if($created){
        $task=Get-ScheduledTask -TaskName $name -TaskPath '\'
        if($task.State -eq 'Running'){Stop-ScheduledTask -TaskName $name -TaskPath '\'}
        Unregister-ScheduledTask -TaskName $name -TaskPath '\' -Confirm:$false
        if(Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction SilentlyContinue){throw 'SYNTHETIC TASK CLEANUP FAILED'}
    }
    if($denied){
        & icacls.exe $fixture /remove:d ('*'+$sid)
        if($LASTEXITCODE -ne 0){throw 'SYNTHETIC ACL CLEANUP FAILED'}
    }
    foreach($leaf in @('fixture.txt','worker.py','request.json','reply.json','reply.tmp')){
        $p=Join-Path $root $leaf
        if(Test-Path -LiteralPath $p){Remove-Item -LiteralPath $p -Force}
    }
    Remove-Item -LiteralPath $root
}
Write-Host 'ISOLATED WINDOWS SCHEDULER ACL SMOKE OK'
