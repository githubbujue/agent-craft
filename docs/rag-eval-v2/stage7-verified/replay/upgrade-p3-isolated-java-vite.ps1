param([Parameter(Mandatory=$true)][string]$StageDir,[Parameter(Mandatory=$true)][string]$StopHelper,[Parameter(Mandatory=$true)][string]$JavaExe,[Parameter(Mandatory=$true)][string]$NodeExe)
$ErrorActionPreference='Stop'
$work=$PSScriptRoot
$m=Get-Content -LiteralPath (Join-Path $work 'demo-workspace.json') -Raw|ConvertFrom-Json
if($m.kind -ne 'agentcraft-isolated-demo-v1' -or $m.work -ne $work -or (Split-Path $work -Leaf) -notlike 'AgentCraft-stage7-isolated-*'){throw 'invalid isolate'}
$root=(Resolve-Path -LiteralPath $m.project).Path
$python=Join-Path $root 'python-service\venv\Scripts\python.exe'
$valid=& $python -c "import pathlib,os,sys; print(int(pathlib.Path(sys.argv[1]).resolve().parent==pathlib.Path(os.environ['TEMP']).resolve()))" $work
if($LASTEXITCODE -ne 0 -or $valid -ne '1'){throw 'invalid canonical Temp'}
$stage=(Resolve-Path -LiteralPath $StageDir).Path
$jar=Join-Path $stage 'target\ai-knowledge-system-0.0.1-SNAPSHOT.jar'
if((Get-FileHash -Algorithm SHA256 -LiteralPath $jar).Hash.ToLower() -ne '359ed7d0c35d5a753a4836d1b1ecfb5f7205e8fc4545feb3c0e943e0b92f9abc'){throw 'P3 jar hash mismatch'}
$jm=Get-Content -Raw -Encoding UTF8 -LiteralPath "$stage\manifest.json"|ConvertFrom-Json
foreach($row in @($jm | Where-Object {$_.path -like 'frontend/src/*'})){
 if((Get-FileHash -LiteralPath (Join-Path $work $row.path) -Algorithm SHA256).Hash.ToLower() -ne $row.before -or (Get-FileHash -LiteralPath (Join-Path $stage $row.path) -Algorithm SHA256).Hash.ToLower() -ne $row.after){throw 'frontend hash mismatch'}
}
$statePath=Join-Path $work 'demo-processes.json'
$state=@(Get-Content -LiteralPath $statePath -Raw|ConvertFrom-Json)
function Owner($port){@(netstat -ano -p TCP|ForEach-Object{if($_ -match "^\s*TCP\s+127\.0\.0\.1:$port\s+\S+\s+LISTENING\s+(\d+)\s*$"){[int]$matches[1]}}|Sort-Object -Unique)}
function Verify($row){$p=Get-CimInstance Win32_Process -Filter "ProcessId=$($row.pid)";if(!$p -or $p.CreationDate.ToUniversalTime().Ticks.ToString() -ne $row.startedTicks -or $p.ExecutablePath -ne $row.exe){throw 'PID identity changed'};return $p}
foreach($port in @(33319,36380,18081,18001,13000)){$ids=@(Owner $port);if($ids.Count -ne 1){throw 'expected isolated listener missing'};$row=@($state|Where-Object {$_.port -eq $port -and $_.pid -eq $ids[0]});if($row.Count -ne 1){throw 'unexpected listener'};$null=Verify $row[0]}
foreach($port in @(13000,18081,18001)){if(@(netstat -ano -p TCP|Where-Object {$_ -match "^\s*TCP\s+\S+:$port\s+\S+\s+ESTABLISHED\s+"}).Count){throw "isolated application still connected $port"}}
$oldJar=Join-Path $work 'agentcraft-demo.jar'
$copy=Join-Path $work 'prior-stage6-agentcraft-demo.jar'
if(Test-Path -LiteralPath $copy){throw 'existing rollback jar'}
# App-only isolated stop; database/FAISS/ledger and Python stay intact.
$helper=(Resolve-Path -LiteralPath $StopHelper).Path
foreach($port in @(13000,18081)){
 $id=@(Owner $port)[0];$row=@($state|Where-Object {$_.pid -eq $id -and $_.port -eq $port})[0];$p=Verify $row
 if(($port -eq 13000 -and ($p.Name -ne 'node.exe' -or $p.CommandLine -notmatch 'vite.*13000')) -or ($port -eq 18081 -and ($p.Name -ne 'java.exe' -or $p.CommandLine -notmatch 'agentcraft-demo\.jar.*18081'))){throw 'wrong isolation application process'}
 $ids=@([int]$id)
 if($port -eq 13000){foreach($child in @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$id")){if($child.Name -notin @('conhost.exe','esbuild.exe','node.exe')){throw 'unexpected Vite child'};$ids+=([int]$child.ProcessId)}}
 & python $helper @ids
 if($LASTEXITCODE -ne 0){# verified idle synthetic test process, no production
  $null=Verify $row
  Stop-Process -Id $id -ErrorAction Stop
 }
 for($i=0;$i -lt 30;$i++){if(!@(Owner $port).Count -and !(Get-Process -Id $id -ErrorAction SilentlyContinue)){break};Start-Sleep 1}
 if(@(Owner $port).Count -or (Get-Process -Id $id -ErrorAction SilentlyContinue)){throw 'isolated stop failed'}
 Write-Host "ISOLATED_STOPPED $port"
}
Copy-Item -LiteralPath $oldJar -Destination $copy
if((Get-FileHash $copy).Hash -ne (Get-FileHash $oldJar).Hash){throw 'rollback copy mismatch'}
Copy-Item -LiteralPath $jar -Destination $oldJar -Force
if((Get-FileHash -LiteralPath $oldJar).Hash -ne (Get-FileHash -LiteralPath $jar).Hash){throw 'new jar mismatch'}
foreach($row in @($jm|Where-Object {$_.path -like 'frontend/src/*'})){Copy-Item -LiteralPath (Join-Path $stage $row.path) -Destination (Join-Path $work $row.path) -Force;if((Get-FileHash -LiteralPath (Join-Path $work $row.path) -Algorithm SHA256).Hash.ToLower() -ne $row.after){throw 'frontend copy mismatch'}}
$state=@($state|Where-Object {$_.port -notin @(13000,18081)})
function SaveState{$tmp=$statePath+'.new';ConvertTo-Json -InputObject @($script:state)|Set-Content -LiteralPath $tmp -Encoding UTF8;[IO.File]::Replace($tmp,$statePath,$statePath+'.previous')}
SaveState
function Record([string]$name,[int]$id,[int]$port){$proc=Get-CimInstance Win32_Process -Filter "ProcessId=$id";if(!$proc){throw 'new process absent'};$script:state+=@{name=$name;pid=$id;port=$port;startedTicks=$proc.CreationDate.ToUniversalTime().Ticks.ToString();exe=$proc.ExecutablePath};SaveState}
function Launch($name,$exe,$argsList,$cwd,[int]$port){
 if(@(Owner $port).Count){throw 'occupied isolated port'}
 $proc=Start-Process -FilePath $exe -ArgumentList $argsList -WorkingDirectory $cwd -WindowStyle Hidden -RedirectStandardOutput (Join-Path $work "$name-p3.log") -RedirectStandardError (Join-Path $work "$name-p3.err.log") -PassThru
 Record $name $proc.Id $port
 for($i=0;$i -lt 80;$i++){if(@(Owner $port).Count -eq 1){if(@(Owner $port)[0] -ne $proc.Id){throw 'unexpected listener'};Write-Host "P3_READY $port PID=$($proc.Id)";return};if($proc.HasExited){throw 'test app exited'};Start-Sleep -Seconds 1}
 throw 'test app timeout'
}
function Q($p){if($p.Contains('"')){throw 'invalid path quote'};return '"'+$p+'"'}
$envPattern='^(SPRING_|JAVA_TOOL_OPTIONS$|JDK_JAVA_OPTIONS$|_JAVA_OPTIONS$|DB_|MYSQL_|REDIS_|QINIU_|JWT_|INTERNAL_TOKEN|AI_SERVICE_URL$|UPLOAD_|SERVER_PORT$)'
$oldEnv=@{}
Get-ChildItem Env: | Where-Object {$_.Name -match $envPattern}|ForEach-Object{$oldEnv[$_.Name]=$_.Value;Remove-Item -LiteralPath ("Env:"+$_.Name)}
try{
 $env:DB_HOST='127.0.0.1';$env:DB_PORT='33319';$env:DB_NAME='agentcraft_demo';$env:DB_USER='demo_test';$env:DB_PASSWORD='demo-isolated-db-fixture'
 $env:REDIS_HOST='127.0.0.1';$env:REDIS_PORT='36380';$env:REDIS_PASSWORD=''
 $env:JWT_SECRET='agentcraft-synthetic-demo-signing-key-0123456789ABCDEF';$env:INTERNAL_TOKEN_FILE=Join-Path $work '.secrets\internal-token'
 $env:AI_SERVICE_URL='http://127.0.0.1:18001/api';$env:UPLOAD_DIR=Join-Path $work 'java-uploads';$env:QINIU_ACCESS_KEY='';$env:QINIU_SECRET_KEY=''
 Launch 'java-demo' (Resolve-Path -LiteralPath $JavaExe).Path @('-Dfile.encoding=UTF-8','-jar',(Q $oldJar),'--server.address=127.0.0.1','--server.port=18081','--schema.auto-upgrade.enabled=false','--spring.sql.init.mode=never','--qiniu.accessKey=',('--upload.dir='+(Q (Join-Path $work 'java-uploads'))),('--upload.temp-dir='+(Q (Join-Path $work 'chat-temp')))) $work 18081
 Launch 'vite-demo' (Resolve-Path -LiteralPath $NodeExe).Path @((Q (Join-Path $work 'frontend\node_modules\vite\bin\vite.js')),'--host','127.0.0.1','--port','13000','--strictPort') (Join-Path $work 'frontend') 13000
}finally{Get-ChildItem Env:|Where-Object {$_.Name -match $envPattern}|ForEach-Object{Remove-Item -LiteralPath ('Env:'+$_.Name)};foreach($key in $oldEnv.Keys){[Environment]::SetEnvironmentVariable($key,[string]$oldEnv[$key],'Process')}}
Write-Host 'P3 isolated application upgrade complete'
