param([Parameter(Mandatory)][string]$WorkDir,[switch]$ConfirmIsolated,[string]$JavaExe='java.exe')
$ErrorActionPreference='Stop'
if(!$ConfirmIsolated){throw 'Explicit -ConfirmIsolated required'}
$work=(Resolve-Path -LiteralPath $WorkDir).Path
$m=Get-Content -LiteralPath (Join-Path $work 'demo-workspace.json') -Raw|ConvertFrom-Json
if($m.kind -ne 'agentcraft-isolated-demo-v1' -or $m.work -ne $work){throw 'Invalid workspace marker'}
$root=(Resolve-Path -LiteralPath $m.project).Path
if($work.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Workspace must be external'}
$python=Join-Path $root 'python-service\venv\Scripts\python.exe'
$java=(Get-Command $JavaExe -CommandType Application).Source
& $python -c 'import mysql.connector,sys;from pathlib import Path;c=mysql.connector.connect(host="127.0.0.1",port=33319,database="agentcraft_demo",user="demo_test",password="demo-isolated-db-fixture");q=c.cursor();q.execute("SELECT @@port,@@datadir,DATABASE()");p,d,n=q.fetchone();assert p==33319 and Path(d).resolve()==Path(sys.argv[1]).resolve()/"mysql-data" and n=="agentcraft_demo";q.close();c.close();print("ISOLATED_DB_VERIFIED")' $work
if($LASTEXITCODE -ne 0){throw 'Isolated database verification failed'}
$statePath=Join-Path $work 'demo-processes.json'
$state=@(Get-Content -LiteralPath $statePath -Raw|ConvertFrom-Json)
function Owner([int]$port){@(netstat -ano -p TCP|ForEach-Object{if($_ -match "^\s*TCP\s+\S+:$port\s+\S+\s+LISTENING\s+(\d+)\s*$"){[int]$matches[1]}}|Sort-Object -Unique)}
foreach($port in @(33319,36380)){
 $ids=@(Owner $port);if($ids.Count -ne 1){throw 'Missing or unexpected demo dependency listener'}
 $row=@($state|Where-Object {$_.pid -eq $ids[0] -and $_.port -eq $port})
 $proc=Get-CimInstance Win32_Process -Filter "ProcessId=$($ids[0])"
 if($row.Count -ne 1 -or !$proc -or $proc.CreationDate.ToUniversalTime().Ticks.ToString() -ne $row[0].startedTicks -or $proc.ExecutablePath -ne $row[0].exe){throw 'Unverified demo dependency identity'}
}
foreach($port in @(18082,18003)){if(@(Owner $port).Count){throw 'Fault-test port occupied; no process killed'}}
function Record($name,[int]$id,[int]$port){
 $p=Get-CimInstance Win32_Process -Filter "ProcessId=$id";if(!$p){throw 'New process identity missing'}
 $script:state+=@{name=$name;pid=$id;startedTicks=$p.CreationDate.ToUniversalTime().Ticks.ToString();port=$port;exe=$p.ExecutablePath}
 ConvertTo-Json -InputObject @($state)|Set-Content -LiteralPath $statePath -Encoding UTF8
}
function StartFault($name,$exe,$argv,[int]$port){
 if(@(Owner $port).Count){throw 'Fault port occupied during launch'}
 $p=Start-Process -FilePath $exe -ArgumentList $argv -WorkingDirectory $work -WindowStyle Hidden -RedirectStandardOutput (Join-Path $work "$name.log") -RedirectStandardError (Join-Path $work "$name.err.log") -PassThru
 Record $name $p.Id $port
 for($i=0;$i -lt 90;$i++){
  $ids=@(Owner $port)
  if($ids.Count -eq 1){$proc=Get-CimInstance Win32_Process -Filter "ProcessId=$($ids[0])";if($ids[0] -eq $p.Id -or $proc.ParentProcessId -eq $p.Id){if($ids[0] -ne $p.Id){Record "$name-listener" $ids[0] $port};return};throw 'Unexpected listener'}
  if($ids.Count -gt 1){throw 'Multiple listeners'};Start-Sleep -Seconds 1
 }
 throw 'Fault listener not ready'
}
$pattern='^(SPRING_|JAVA_TOOL_OPTIONS$|JDK_JAVA_OPTIONS$|_JAVA_OPTIONS$|DB_|MYSQL_|REDIS_|QINIU_|JWT_|INTERNAL_TOKEN|AI_SERVICE_URL$|UPLOAD_|SERVER_PORT$)'
$old=@{};Get-ChildItem Env:|Where-Object {$_.Name -match $pattern}|ForEach-Object {$old[$_.Name]=$_.Value}
try{
 Get-ChildItem Env:|Where-Object {$_.Name -match $pattern}|ForEach-Object {Remove-Item -LiteralPath ("Env:"+$_.Name)}
 $env:DB_HOST='127.0.0.1';$env:DB_PORT='33319';$env:DB_NAME='agentcraft_demo';$env:DB_USER='demo_test';$env:DB_PASSWORD='demo-isolated-db-fixture'
 $env:REDIS_HOST='127.0.0.1';$env:REDIS_PORT='36380';$env:REDIS_PASSWORD=''
 $env:JWT_SECRET='agentcraft-synthetic-demo-signing-key-0123456789ABCDEF';$env:INTERNAL_TOKEN_FILE=Join-Path $work '.secrets\internal-token'
 $env:AI_SERVICE_URL='http://127.0.0.1:18003/api';$env:QINIU_ACCESS_KEY='';$env:UPLOAD_DIR=Join-Path $work 'java-uploads'
 StartFault 'fault-stub' $python @('-m','uvicorn','sse_fault_app:app','--host','127.0.0.1','--port','18003') 18003
 StartFault 'fault-java' $java @('-Dfile.encoding=UTF-8','-jar',('"'+(Join-Path $work 'agentcraft-demo.jar')+'"'),'--server.address=127.0.0.1','--server.port=18082','--schema.auto-upgrade.enabled=false','--spring.sql.init.mode=never','--qiniu.accessKey=') 18082
 Write-Host 'Separate fault stub 18003 / Java 18082 ready. RAG demo routing unchanged. Run test_sse_fault.py after; stop-demo.ps1 records these processes too.'
}finally{
 Get-ChildItem Env:|Where-Object {$_.Name -match $pattern}|ForEach-Object {Remove-Item -LiteralPath ("Env:"+$_.Name)}
 foreach($k in $old.Keys){[Environment]::SetEnvironmentVariable($k,[string]$old[$k],'Process')}
}
