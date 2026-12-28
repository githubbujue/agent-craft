param([Parameter(Mandatory)][string]$WorkDir,[Parameter(Mandatory)][string]$MysqlBin,[Parameter(Mandatory)][string]$RedisExe,[string]$JavaExe='java.exe',[string]$NodeExe='node.exe')
$ErrorActionPreference='Stop'
$work=(Resolve-Path -LiteralPath $WorkDir).Path
$m=Get-Content -LiteralPath (Join-Path $work 'demo-workspace.json') -Raw|ConvertFrom-Json
if($m.kind -ne 'agentcraft-isolated-demo-v1' -or $m.work -ne $work){throw 'Invalid workspace marker'}
$root=(Resolve-Path -LiteralPath $m.project).Path
if($work.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Workspace must be external'}
if(Test-Path -LiteralPath (Join-Path $work 'mysql-data')){throw 'Existing data: preserved; create a fresh workspace for replay.'}
function OwnPort($port){@(netstat -ano -p TCP|ForEach-Object{if($_ -match "^\s*TCP\s+\S+:$port\s+\S+\s+LISTENING\s+(\d+)\s*$"){[int]$matches[1]}}|Sort-Object -Unique)}
foreach($port in @(33319,36380,18081,18001,13000)){if(@(OwnPort $port).Count){throw "Demo port $port occupied; nothing stopped."}}
$mysqlBin=(Resolve-Path -LiteralPath $MysqlBin).Path;$redis=(Resolve-Path -LiteralPath $RedisExe).Path
$python=Join-Path $root 'python-service\venv\Scripts\python.exe'
function ResolveSingleExe([string]$name){
 if([IO.Path]::IsPathRooted($name)){
  $resolved=(Resolve-Path -LiteralPath $name).Path
  if(!(Test-Path -LiteralPath $resolved -PathType Leaf) -or [IO.Path]::GetExtension($resolved) -ne '.exe'){throw 'Executable absolute path required'}
  return [string]$resolved
 }
 $matches=@(Get-Command $name -CommandType Application -All | Select-Object -ExpandProperty Source -Unique)
 if($matches.Count -ne 1){throw "Executable resolution ambiguous: $name. Pass an explicit absolute executable path."}
 return [string]$matches[0]
}
$java=ResolveSingleExe $JavaExe;$node=ResolveSingleExe $NodeExe
$mysqld=Join-Path $mysqlBin 'mysqld.exe';$datadir=Join-Path $work 'mysql-data'
foreach($f in @($mysqld,$redis,$python,$java,$node)){if(!(Test-Path -LiteralPath $f -PathType Leaf)){throw 'Missing executable'}}
$statePath=Join-Path $work 'demo-processes.json'
if(Test-Path -LiteralPath $statePath){throw 'Process state already exists; use fresh workspace.'}
foreach($name in @('stage7-budget.json','guarded_run.py','stage7_budget_guard.py','run_demo_uvicorn.py')){if(!(Test-Path -LiteralPath (Join-Path $work $name) -PathType Leaf)){throw 'Prepare approved Stage7 budget before starting'}}
$state=@()
function Record($name,[int]$id,[int]$port){
 $p=Get-CimInstance Win32_Process -Filter "ProcessId=$id"
 if(!$p){throw 'Launched process not found'}
 $script:state+=@{name=$name;pid=$id;startedTicks=$p.CreationDate.ToUniversalTime().Ticks.ToString();port=$port;exe=$p.ExecutablePath}
 ConvertTo-Json -InputObject @($state)|Set-Content -LiteralPath $statePath -Encoding UTF8
}
function WaitPort([int]$port,[int]$launched,$name){
 for($i=0;$i -lt 100;$i++){
  $ids=@(OwnPort $port);if($ids.Count -eq 1){
   $p=Get-CimInstance Win32_Process -Filter "ProcessId=$($ids[0])"
   if($ids[0] -eq $launched -or $p.ParentProcessId -eq $launched){if($ids[0] -ne $launched){Record "$name-listener" $ids[0] $port};return}
   throw "Unexpected listener on $port"
  };if($ids.Count -gt 1){throw 'Multiple listeners'};Start-Sleep -Seconds 1
 };throw "Demo service did not listen: $name"
}
function Q($p){if($p.Contains('"')){throw 'Unsupported path'};return '"'+$p+'"'}
function Launch($name,$exe,$argsList,$cwd,[int]$port){
 if(@(OwnPort $port).Count){throw 'Port occupied during demo start'}
 $p=Start-Process -FilePath $exe -ArgumentList $argsList -WorkingDirectory $cwd -WindowStyle Hidden -RedirectStandardOutput (Join-Path $work "$name.log") -RedirectStandardError (Join-Path $work "$name.err.log") -PassThru
 Record $name $p.Id $port;WaitPort $port $p.Id $name;Write-Host "$name listening on $port"
}
# Validate exact existing budget ledger before starting even the isolated infrastructure.
& $python -c 'import sys,json; from pathlib import Path; w=Path(sys.argv[1]).resolve(); sys.path.insert(0,str(w)); from stage7_budget_guard import workspace,Ledger; assert workspace(w)==w; b=json.loads((w/"stage7-budget.json").read_text(encoding="utf-8-sig")); L=Ledger(w/"stage7-provider-attempts.sqlite3",b["limits"],b["ledger_id"],create=False); print("ISOLATED_BUDGET_PREFLIGHT_OK",L.summary()["total_reserved_microyuan"])' $work
if($LASTEXITCODE -ne 0){throw 'Isolated budget ledger preflight failed; no service started'}
New-Item -ItemType Directory -Path $datadir|Out-Null
$init=Start-Process -FilePath $mysqld -ArgumentList @('--no-defaults','--initialize-insecure',('--basedir='+(Q (Split-Path $mysqlBin))),('--datadir='+(Q $datadir))) -WindowStyle Hidden -WorkingDirectory $work -RedirectStandardOutput (Join-Path $work 'mysql-init.log') -RedirectStandardError (Join-Path $work 'mysql-init.err.log') -Wait -PassThru
if($init.ExitCode -ne 0){throw 'Isolated MySQL initialization failed'}
Launch 'mysql-demo' $mysqld @('--no-defaults',('--basedir='+(Q (Split-Path $mysqlBin))),('--datadir='+(Q $datadir)),'--port=33319','--bind-address=127.0.0.1','--mysqlx=OFF','--skip-log-bin',('--log-error='+(Q (Join-Path $work 'mysql.err.log')))) $work 33319
Launch 'redis-demo' $redis @('--bind','127.0.0.1','--port','36380','--save','""','--appendonly','no','--dir',(Q $work)) $work 36380
# Preserve caller's process-scoped configuration even when invoked using &.
$envPattern='^(SPRING_|JAVA_TOOL_OPTIONS$|JDK_JAVA_OPTIONS$|_JAVA_OPTIONS$|DB_|MYSQL_|REDIS_|QINIU_|JWT_|INTERNAL_TOKEN|AI_SERVICE_URL$|UPLOAD_|SERVER_PORT$|AGENTCRAFT_PROJECT_ROOT$)'
$oldEnv=@{}
Get-ChildItem Env: | Where-Object {$_.Name -match $envPattern} | ForEach-Object {$oldEnv[$_.Name]=$_.Value}
try {
$env:AGENTCRAFT_PROJECT_ROOT=$root
& $python (Join-Path $work 'init_isolated.py')
if($LASTEXITCODE -ne 0){throw 'Isolated database init failed; use stop-demo.ps1 if needed'}
# Prevent inherited Java/Spring configuration from reconnecting to production.
Get-ChildItem Env:|Where-Object {$_.Name -match '^(SPRING_|JAVA_TOOL_OPTIONS$|JDK_JAVA_OPTIONS$|_JAVA_OPTIONS$|DB_|MYSQL_|REDIS_|QINIU_|JWT_|INTERNAL_TOKEN|AI_SERVICE_URL$|UPLOAD_|SERVER_PORT$)'}|ForEach-Object{Remove-Item -LiteralPath ("Env:"+$_.Name)}
$env:DB_HOST='127.0.0.1';$env:DB_PORT='33319';$env:DB_NAME='agentcraft_demo';$env:DB_USER='demo_test';$env:DB_PASSWORD='demo-isolated-db-fixture'
$env:REDIS_HOST='127.0.0.1';$env:REDIS_PORT='36380';$env:REDIS_PASSWORD=''
$env:JWT_SECRET='agentcraft-synthetic-demo-signing-key-0123456789ABCDEF';$env:INTERNAL_TOKEN_FILE=Join-Path $work '.secrets\internal-token'
$env:AI_SERVICE_URL='http://127.0.0.1:18001/api';$env:UPLOAD_DIR=Join-Path $work 'java-uploads';$env:QINIU_ACCESS_KEY=''
$launchOutput=& $python (Join-Path $work 'launch_demo_python.py') --budget-enabled
if($LASTEXITCODE -ne 0){throw 'Isolated Python launch failed'}
$launchLine=$launchOutput|Where-Object {$_ -match '^ISOLATED_PYTHON_LAUNCHED_PID (\d+)'}|Select-Object -Last 1
if(!$launchLine -or $launchLine -notmatch '^ISOLATED_PYTHON_LAUNCHED_PID (\d+)'){throw 'Python launch identity missing'}
$pythonId=[int]$matches[1];Record 'python-demo' $pythonId 18001;WaitPort 18001 $pythonId 'python-demo'
Launch 'java-demo' $java @('-Dfile.encoding=UTF-8','-jar',(Q (Join-Path $work 'agentcraft-demo.jar')),'--server.address=127.0.0.1','--server.port=18081','--schema.auto-upgrade.enabled=false','--spring.sql.init.mode=never','--qiniu.accessKey=',('--upload.dir='+(Q (Join-Path $work 'java-uploads'))),('--upload.temp-dir='+(Q (Join-Path $work 'chat-temp')))) $work 18081
Launch 'vite-demo' $node @((Q (Join-Path $work 'frontend\node_modules\vite\bin\vite.js')),'--host','127.0.0.1','--port','13000','--strictPort') (Join-Path $work 'frontend') 13000
Write-Host 'Demo listeners ready at http://127.0.0.1:13000. Provider calls occur only on subsequent upload/query. Use the copied test scripts.'

} finally {
 Get-ChildItem Env: | Where-Object {$_.Name -match $envPattern} | ForEach-Object {Remove-Item -LiteralPath ("Env:"+$_.Name)}
 foreach($key in $oldEnv.Keys){[Environment]::SetEnvironmentVariable($key,[string]$oldEnv[$key],'Process')}
}
