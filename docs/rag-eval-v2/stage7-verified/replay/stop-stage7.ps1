param([Parameter(Mandatory)][string]$WorkDir,[Parameter(Mandatory)][string]$MysqlBin,[Parameter(Mandatory)][string]$RedisExe,[switch]$PurgeData)
$ErrorActionPreference='Stop'
$work=(Resolve-Path -LiteralPath $WorkDir).Path
$m=Get-Content -LiteralPath (Join-Path $work 'demo-workspace.json') -Raw|ConvertFrom-Json
if($m.kind -ne 'agentcraft-isolated-demo-v1' -or $m.work -ne $work){throw 'Invalid workspace marker'}
$root=(Resolve-Path -LiteralPath $m.project).Path
if($work.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Workspace must be external'}
$state=@(Get-Content -LiteralPath (Join-Path $work 'demo-processes.json') -Raw|ConvertFrom-Json)
function Owner($port){@(netstat -ano -p TCP|ForEach-Object{if($_ -match "^\s*TCP\s+\S+:$port\s+\S+\s+LISTENING\s+(\d+)\s*$"){[int]$matches[1]}}|Sort-Object -Unique)}
function Verify($row){
 $p=Get-CimInstance Win32_Process -Filter "ProcessId=$($row.pid)" -ErrorAction Stop
 if(!$p){return $null}
 if($p.CreationDate.ToUniversalTime().Ticks.ToString() -ne $row.startedTicks -or $p.ExecutablePath -ne $row.exe){throw 'Process identity changed; refusing to stop.'}
 return $p
}
foreach($port in @(33319,36380,18081,18001,13000,18082,18003)){
 $ids=@(Owner $port)
 foreach($id in $ids){
  $row=@($state|Where-Object {$_.pid -eq $id -and $_.port -eq $port})
  if($row.Count -ne 1 -or !(Verify $row[0])){throw "Unknown owner of demo port $port; no stop performed"}
 }
}
# Verify every extant recorded identity before modifying any process.
foreach($row in $state){$null=Verify $row}
foreach($row in @($state|Where-Object {$_.port -in @(13000,18081,18001,18082,18003)}|Sort-Object port -Descending)){
 if(Verify $row){Stop-Process -Id $row.pid -ErrorAction Stop}
}
$mysql=(Join-Path $MysqlBin 'mysql.exe');$mysqladmin=(Join-Path $MysqlBin 'mysqladmin.exe')
if(@(Owner 33319).Count){
 $actual=& $mysql --no-defaults --protocol=TCP --host=127.0.0.1 --port=33319 --user=root --batch --skip-column-names -e "SELECT @@datadir"
 if($LASTEXITCODE -ne 0 -or !$actual -or (Resolve-Path -LiteralPath ([string]($actual|Select-Object -Last 1))).Path.TrimEnd('\') -ne (Join-Path $work 'mysql-data')){throw 'Isolated datadir not verified; refusing MySQL shutdown'}
 & $mysqladmin --no-defaults --protocol=TCP --host=127.0.0.1 --port=33319 --user=root shutdown
 if($LASTEXITCODE -ne 0){throw 'Isolated MySQL graceful shutdown failed'}
}
if(@(Owner 36380).Count){
 $cli=Join-Path (Split-Path $RedisExe -Parent) 'redis-cli.exe'
 $actual=& $cli -h 127.0.0.1 -p 36380 --raw CONFIG GET dir
 if($LASTEXITCODE -ne 0){throw 'Redis directory query failed'}
 $raw=[string]($actual|Select-Object -Last 1)
 if($raw -match '^/cygdrive/([a-zA-Z])/(.*)$'){$raw=$matches[1].ToUpper()+':\'+$matches[2].Replace('/','\')}
 if((Resolve-Path -LiteralPath $raw).Path.TrimEnd('\') -ne $work.TrimEnd('\')){throw 'Isolated Redis dir not verified'}
 & $cli -h 127.0.0.1 -p 36380 shutdown nosave
 if($LASTEXITCODE -ne 0){throw 'Isolated Redis shutdown failed'}
}
for($i=0;$i -lt 40;$i++){
 $remaining=@(33319,36380,18081,18001,13000,18082,18003|Where-Object {@(Owner $_).Count})
 if(!$remaining.Count){break};Start-Sleep -Seconds 1
}
foreach($port in @(33319,36380,18081,18001,13000,18082,18003)){if(@(Owner $port).Count){throw 'A demo port remains occupied; data retained'}}
foreach($row in $state){if(Verify $row){throw 'Recorded demo process remains running; data retained'}}
if($PurgeData){
 # Only explicit test-data children; never recurse the workspace/its frontend junction.
 foreach($name in @('mysql-data','faiss','faiss_backup','java-uploads','chat-temp','py-temp')){
  $p=Join-Path $work $name
  if(Test-Path -LiteralPath $p){
   $resolved=(Resolve-Path -LiteralPath $p).Path
   if($resolved -ne $p -or !$resolved.StartsWith($work+'\',[StringComparison]::OrdinalIgnoreCase) -or ((Get-Item -LiteralPath $p).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Unsafe test data target'}
   if(@(Get-ChildItem -LiteralPath $p -Recurse -Force -Attributes ReparsePoint).Count){throw 'Reparse child found; refusing purge'}
   Remove-Item -LiteralPath $p -Recurse -Force
  }
 }
}
Write-Host 'Demo processes stopped. Results, corpus, and source retained; no production service touched.'
