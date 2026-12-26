[CmdletBinding(DefaultParameterSetName='Start')]
param([Parameter(ParameterSetName='Status')][switch]$Status,[Parameter(ParameterSetName='DryRun')][switch]$DryRun,[string]$ProjectRoot=$PSScriptRoot,[string]$JavaExe,[string]$PythonExe,[string]$NodeExe)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $ProjectRoot).Path
function Fail($m){throw $m}
$pyDir=Join-Path $root 'python-service'; $frontDir=Join-Path $root 'frontend'
$jar=Join-Path $root 'target\ai-knowledge-system-0.0.1-SNAPSHOT.jar'
$vite=Join-Path $frontDir 'node_modules\vite\bin\vite.js'
if(!(Test-Path -LiteralPath (Join-Path $root 'pom.xml')) -or !(Test-Path -LiteralPath (Join-Path $pyDir 'main.py')) -or !(Test-Path -LiteralPath (Join-Path $frontDir 'package.json'))){Fail 'Not an AgentCraft project root.'}
function FindExe($given,$fallback,$cmdName){
 if($given){return (Resolve-Path -LiteralPath $given).Path}
 if($fallback -and (Test-Path -LiteralPath $fallback -PathType Leaf)){return (Resolve-Path -LiteralPath $fallback).Path}
 $cmd=Get-Command $cmdName -CommandType Application -ErrorAction SilentlyContinue|Select-Object -First 1
 if($cmd){return $cmd.Source}
}
$javaHome=if($env:JAVA_HOME){Join-Path $env:JAVA_HOME 'bin\java.exe'}
$JavaExe=FindExe $JavaExe $javaHome 'java.exe';$NodeExe=FindExe $NodeExe $null 'node.exe'
if(!$PythonExe){$PythonExe=Join-Path $pyDir 'venv\Scripts\python.exe'}
function Owners([int]$port){@(netstat.exe -ano -p tcp | ForEach-Object {if($_ -match "^\s*TCP\s+\S+:$port\s+\S+\s+LISTENING\s+(\d+)\s*$"){[int]$matches[1]}}|Sort-Object -Unique)}
function CwdMatches([int]$processId,[string]$dir){
 $p=Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue|Select-Object -First 1
 if(!$p){return $false}
 try { $out=& $p.Source -c 'import os,sys,psutil; print(int(os.path.normcase(os.path.realpath(psutil.Process(int(sys.argv[1])).cwd()))==os.path.normcase(os.path.realpath(sys.argv[2]))))' $processId $dir 2>$null; return ($LASTEXITCODE -eq 0 -and ($out|Select-Object -Last 1) -eq '1') }catch{return $false}
}
function IsOurs($name,[int]$processId){
 try{
 $p=Get-CimInstance Win32_Process -Filter "ProcessId=$processId"; $line=[string]$p.CommandLine
 switch($name){
 'Java' {return ($p.Name -ieq 'java.exe' -and $line -match 'ai-knowledge-system-0\.0\.1-SNAPSHOT\.jar' -and ($line.IndexOf($jar,[StringComparison]::OrdinalIgnoreCase) -ge 0 -or (CwdMatches $processId $root)))}
 'Python' {return ($p.Name -ieq 'python.exe' -and $line -match 'uvicorn\s+main:app' -and (CwdMatches $processId $pyDir))}
 'Frontend' {return ($p.Name -ieq 'node.exe' -and $line -match 'vite' -and ($line.IndexOf($vite,[StringComparison]::OrdinalIgnoreCase) -ge 0 -or (CwdMatches $processId $frontDir)))}
 }
 }catch{return $false}
}
$services=@(@{Name='Python';Port=8000},@{Name='Java';Port=8080},@{Name='Frontend';Port=3000})
$unknown=$false
foreach($s in $services){
 $ids=@(Owners $s.Port)
 if(!$ids.Count){$s.State='free'}
 elseif($ids.Count -eq 1 -and (IsOurs $s.Name $ids[0])){$s.State='already-running'}
 else{$s.State='occupied-unverified';$unknown=$true}
 Write-Host ("{0,-10} {1}: {2}" -f $s.Name,$s.Port,$s.State)
}
$depsOk=$true
foreach($d in @(@{Name='MySQL';Port=3306},@{Name='Redis';Port=6379})){
 $present=@(Owners $d.Port).Count -gt 0;if(!$present){$depsOk=$false}
 Write-Host ("{0,-10} {1}: {2}" -f $d.Name,$d.Port,$(if($present){'listener present (not authenticated)'}else{'not listening'}))
}
function JwtReady{
 try {
 if((Test-Path Env:JWT_SECRET) -or (Test-Path Env:JWT_SECRET_FILE)){return $false}
 $p=Join-Path $root '.secrets\jwt-secret.local';$item=Get-Item -LiteralPath $p
 if($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.Length -gt 258){return $false}
 $acl=Get-Acl -LiteralPath $p;$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
 if(!$acl.AreAccessRulesProtected){return $false}
 foreach($entry in $acl.Access){if($entry.AccessControlType -eq 'Allow' -and $entry.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value -notin @($sid,'S-1-5-32-544','S-1-5-18')){return $false}}
 # Validate privately in memory. No value, fingerprint, or length emitted.
 $v=[IO.File]::ReadAllText($p)
 if($v.EndsWith([string][char]13+[char]10)){$v=$v.Substring(0,$v.Length-2)}
 elseif($v.EndsWith([string][char]10)){$v=$v.Substring(0,$v.Length-1)}
 return ($v -cmatch '^[A-Za-z0-9_-]{43,256}$' -and !$v.Contains([char]10) -and !$v.Contains([char]13) -and @($v.ToCharArray()|Sort-Object -CaseSensitive -Unique).Count -ge 12)
 }catch{return $false}
}
$jwtOk=JwtReady;Write-Host "Shared JWT ready (private, valid, no env override): $jwtOk"
$filesOk=$true;foreach($f in @($JavaExe,$PythonExe,$NodeExe,$jar,$vite)){if(!$f -or !(Test-Path -LiteralPath $f -PathType Leaf)){$filesOk=$false}}
Write-Host "Runtimes and prebuilt artifacts present: $filesOk"
if($Status){Write-Host 'Status only; nothing changed.';if(!$jwtOk -or $unknown -or !$depsOk -or !$filesOk){exit 1};exit 0}
if(!$jwtOk){Fail 'Shared JWT file absent/invalid/unsafe or inherited JWT override. Fix privately.'}
if($unknown){Fail 'A service port is occupied by an unverified process. No process was stopped.'}
if(!$depsOk){Fail 'Existing local MySQL and Redis listeners required. Nothing started.'}
if(!$filesOk){Fail 'Missing executable or prebuilt artifact; prepare separately.'}
foreach($k in @('DB_HOST','REDIS_HOST')){ $v=[Environment]::GetEnvironmentVariable($k);if($v -and $v -notin @('localhost','127.0.0.1','::1')){Fail 'Nonlocal Java dependency configuration.'} }
foreach($pair in @(@('DB_PORT','3306'),@('REDIS_PORT','6379'),@('SERVER_PORT','8080'))){$v=[Environment]::GetEnvironmentVariable($pair[0]);if($v -and $v -ne $pair[1]){Fail 'Unexpected Java port override.'}}
if($env:AI_SERVICE_URL -and $env:AI_SERVICE_URL -notin @('http://127.0.0.1:8000/api','http://localhost:8000/api')){Fail 'Unexpected AI service URL.'}
foreach($k in @('SPRING_APPLICATION_JSON','SPRING_CONFIG_LOCATION','SPRING_CONFIG_ADDITIONAL_LOCATION','SPRING_CONFIG_IMPORT','SPRING_PROFILES_ACTIVE','SPRING_DATASOURCE_URL','SPRING_DATA_REDIS_HOST','SPRING_DATA_REDIS_PORT','JAVA_TOOL_OPTIONS','JDK_JAVA_OPTIONS','_JAVA_OPTIONS')){if([Environment]::GetEnvironmentVariable($k)){Fail 'External Spring/JVM override is set. Review separately.'}}
# Inspect only necessary effective nonsecret connection settings, without displaying any values.
$code='import os,sys; from dotenv import dotenv_values; from pathlib import Path; p=Path(sys.argv[1]); e=dotenv_values(p) if p.is_file() else {}; v=lambda k,d:os.environ.get(k,e.get(k,d)); hosts={"localhost","127.0.0.1","::1"}; print("OK" if v("MYSQL_HOST","localhost") in hosts and v("MYSQL_PORT","3306")=="3306" and v("REDIS_HOST","localhost") in hosts and v("REDIS_PORT","6379")=="6379" and str(v("USE_MILVUS","true")).lower() in ("false","0","no","off") else "BLOCK")'
try{$result=& $PythonExe -c $code (Join-Path $pyDir '.env') 2>$null}catch{Fail 'Python configuration validation failed.'}
if($LASTEXITCODE -ne 0 -or ($result|Select-Object -Last 1) -ne 'OK'){Fail 'Python configuration unavailable, non-local, or not native FAISS.'}
Write-Host 'Native configuration valid (dependency listeners only, not DB authentication).'
if($DryRun){Write-Host 'Dry run only; nothing changed.';exit 0}
if(@($services|Where-Object {$_.State -eq 'free'}).Count -eq 0){Write-Host 'All services already running; nothing changed.';exit 0}
$logs=Join-Path $root 'logs';New-Item -ItemType Directory -Path $logs -Force|Out-Null
$stamp=(Get-Date -Format 'yyyyMMdd-HHmmssfff')+'-'+$PID
function Q($s){if($s.Contains('"')){Fail 'Unsupported executable path quoting.'};return '"'+$s+'"'}
function Launch($name,[int]$port,$exe,$dir,[string[]]$argv){
 if(@(Owners $port).Count){Fail 'Port occupied during startup; no process stopped.'}
 $out=Join-Path $logs "native-$name-$stamp.log";$err=Join-Path $logs "native-$name-$stamp.err.log"
 $p=Start-Process -FilePath $exe -ArgumentList $argv -WorkingDirectory $dir -WindowStyle Hidden -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
 for($i=0;$i -lt 90;$i++){
  Start-Sleep -Seconds 1;$ids=@(Owners $port)
  if($ids.Count -eq 1){ $proc=Get-CimInstance Win32_Process -Filter "ProcessId=$($ids[0])"; $owned=$ids[0] -eq $p.Id -or $proc.ParentProcessId -eq $p.Id; $expected=(IsOurs $name $ids[0]) -or ($name -eq 'Python' -and $proc.Name -ieq 'python.exe' -and $proc.CommandLine -match 'uvicorn\s+main:app'); if($owned -and $expected){Write-Host "$name listener ready on $port; local log $out";return}}
  if($p.HasExited -or $ids.Count){break}
 }
 Fail "$name did not reach verified listener. Inspect local logs; no automatic termination."
}
$env:PYTHONUTF8='1';$env:PYTHONIOENCODING='utf-8';$env:HF_HUB_OFFLINE='1';$env:TRANSFORMERS_OFFLINE='1'
if(($services|Where-Object Name -eq 'Python').State -eq 'free'){Launch 'Python' 8000 $PythonExe $pyDir @('-m','uvicorn','main:app','--host','127.0.0.1','--port','8000')}
if(($services|Where-Object Name -eq 'Java').State -eq 'free'){Launch 'Java' 8080 $JavaExe $root @('-Dfile.encoding=UTF-8','-Dstdout.encoding=UTF-8','-Dstderr.encoding=UTF-8','-jar',(Q $jar),'--server.address=127.0.0.1','--server.port=8080','--schema.auto-upgrade.enabled=false','--spring.sql.init.mode=never')}
if(($services|Where-Object Name -eq 'Frontend').State -eq 'free'){Launch 'Frontend' 3000 $NodeExe $frontDir @((Q $vite),'--host','127.0.0.1','--port','3000','--strictPort')}
Write-Host 'Native listeners ready. Open http://127.0.0.1:3000/login or /admin/login.'
Write-Host 'Listener readiness is not full authenticated application health.'
