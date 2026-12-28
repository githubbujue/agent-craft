param([Parameter(Mandatory)][string]$WorkDir,[ValidateRange(1,50)][int]$TopK,[ValidateRange(0.0,1.0)][double]$Threshold,[ValidatePattern('^[a-z][a-z0-9_-]{0,31}$')][string]$RetrievalPolicy,[ValidatePattern('^[a-z][a-z0-9_-]{0,31}$')][string]$EvidencePolicy,[switch]$ConfirmIdle,[switch]$AllowLegacyStop)
$ErrorActionPreference='Stop'
$work=(Resolve-Path -LiteralPath $WorkDir).Path
$m=Get-Content -LiteralPath (Join-Path $work 'demo-workspace.json') -Raw|ConvertFrom-Json
if($m.kind -ne 'agentcraft-isolated-demo-v1' -or $m.work -ne $work){throw 'Invalid workspace marker'}
$root=(Resolve-Path -LiteralPath $m.project).Path
if($work.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase) -or $work -eq $root -or (Split-Path $work -Leaf) -notlike 'AgentCraft-stage7-isolated-*'){throw 'Must be an external Stage7 temp workspace'}
# Resolve Windows 8.3 aliases via Python realpath; require exact Temp parent.
$canonical=& (Join-Path $root 'python-service\venv\Scripts\python.exe') -c "import pathlib,os,sys; print(int(pathlib.Path(sys.argv[1]).resolve().parent==pathlib.Path(os.environ['TEMP']).resolve()))" $work
if($LASTEXITCODE -ne 0 -or $canonical -ne '1'){throw 'Must be exact canonical Temp parent'}
if(!$ConfirmIdle){throw 'Stop benchmark requests and pass -ConfirmIdle'}
$statePath=Join-Path $work 'demo-processes.json';$state=@(Get-Content -LiteralPath $statePath -Raw|ConvertFrom-Json)
function Owner($port){@(netstat -ano -p TCP|ForEach-Object{if($_ -match "^\s*TCP\s+\S+:$port\s+\S+\s+LISTENING\s+(\d+)\s*$"){[int]$matches[1]}}|Sort-Object -Unique)}
function Verify($row){$p=Get-CimInstance Win32_Process -Filter "ProcessId=$($row.pid)";if(!$p){throw 'Recorded process not running'};if($p.CreationDate.ToUniversalTime().Ticks.ToString() -ne $row.startedTicks -or $p.ExecutablePath -ne $row.exe){throw 'PID identity changed'};return $p}
foreach($port in @(33319,36380,18081,18001,13000)){$ids=@(Owner $port);if($ids.Count -ne 1){throw "Demo port $port must have one listener"};$row=@($state|Where-Object {$_.port -eq $port -and $_.pid -eq $ids[0]});if($row.Count -ne 1){throw 'Unexpected listener'};$null=Verify $row[0]}
$old=@($state|Where-Object {$_.port -eq 18001});$listener=@($old|Where-Object {$_.pid -eq @(Owner 18001)[0]})[0]
foreach($row in $old){$null=Verify $row}
$proc=Verify $listener
$isCooperative=$proc.CommandLine.Contains((Join-Path $work 'run_demo_uvicorn.py'))
if(!$isCooperative -and (!$AllowLegacyStop -or $proc.CommandLine -notmatch '(?i)-m\s+uvicorn\s+main:app.*--port\s+18001')){throw 'Legacy listener lacks cooperative shutdown; explicit -AllowLegacyStop required after confirming idle'}
$active=@(netstat -ano -p TCP|Where-Object {$_ -match '^\s*TCP\s+\S+:18001\s+\S+\s+ESTABLISHED\s+'});if($active.Count){throw 'Python has established connections; wait for idle'}
$python=Join-Path $root 'python-service\venv\Scripts\python.exe';$launcher=Join-Path $work 'launch_demo_python.py';$runner=Join-Path $work 'run_demo_uvicorn.py';$shutdown=Join-Path $work 'python-demo.shutdown'
foreach($f in @($python,$launcher,$runner)){if(!(Test-Path -LiteralPath $f -PathType Leaf)){throw 'Missing launcher files'}}
if(Test-Path -LiteralPath $shutdown){throw 'Stale shutdown marker; inspect before retry'}
$argv=@('--budget-enabled');if($PSBoundParameters.ContainsKey('TopK')){$argv+=@('--top-k',"$TopK")};if($PSBoundParameters.ContainsKey('Threshold')){$argv+=@('--threshold',$Threshold.ToString([Globalization.CultureInfo]::InvariantCulture))};if($RetrievalPolicy){$argv+=@('--retrieval-policy',$RetrievalPolicy)};if($EvidencePolicy){$argv+=@('--evidence-policy',$EvidencePolicy)}
$previous=$env:AGENTCRAFT_PROJECT_ROOT
try{$env:AGENTCRAFT_PROJECT_ROOT=$root;& $python $launcher @argv --verify-isolation-only;if($LASTEXITCODE -ne 0){throw 'Override/isolation validation failed'}}finally{$env:AGENTCRAFT_PROJECT_ROOT=$previous}
# Recheck exact listener identity and idle immediately before stopping.
$null=Verify $listener;if(@(netstat -ano -p TCP|Where-Object {$_ -match '^\s*TCP\s+\S+:18001\s+\S+\s+ESTABLISHED\s+'}).Count){throw 'Python connections appeared'}
if($isCooperative){New-Item -ItemType File -Path $shutdown|Out-Null}else{Stop-Process -Id $listener.pid -ErrorAction Stop}
for($i=0;$i -lt 80;$i++){if(!@(Owner 18001).Count -and !@($old|Where-Object {Get-Process -Id $_.pid -ErrorAction SilentlyContinue}).Count){break};Start-Sleep -Seconds 1}
if(@(Owner 18001).Count -or @($old|Where-Object {Get-Process -Id $_.pid -ErrorAction SilentlyContinue}).Count){throw 'Python did not exit; no extra process stopped'}
if($isCooperative){Remove-Item -LiteralPath $shutdown}
$state=@($state|Where-Object {$_.port -ne 18001})
function SaveState{ $tmp=$statePath+'.new';ConvertTo-Json -InputObject @($script:state)|Set-Content -LiteralPath $tmp -Encoding UTF8;[IO.File]::Replace($tmp,$statePath,($statePath+".previous"))}
SaveState
function Record([string]$name,[int]$id){$p=Get-CimInstance Win32_Process -Filter "ProcessId=$id";if(!$p){throw 'New Python process vanished'};$script:state+=@{name=$name;pid=$id;startedTicks=$p.CreationDate.ToUniversalTime().Ticks.ToString();port=18001;exe=$p.ExecutablePath};SaveState}
$previous=$env:AGENTCRAFT_PROJECT_ROOT
try{$env:AGENTCRAFT_PROJECT_ROOT=$root;$launchOutput=& $python $launcher @argv;if($LASTEXITCODE -ne 0){throw 'Python launch failed; existing state preserved'};$line=$launchOutput|Where-Object {$_ -match '^ISOLATED_PYTHON_LAUNCHED_PID (\d+)'}|Select-Object -Last 1;if(!$line -or $line -notmatch '^ISOLATED_PYTHON_LAUNCHED_PID (\d+)'){throw 'Launch PID missing'};$id=[int]$matches[1];Record 'python-demo' $id}finally{$env:AGENTCRAFT_PROJECT_ROOT=$previous}
for($i=0;$i -lt 100;$i++){$ids=@(Owner 18001);if($ids.Count -eq 1){$p=Get-CimInstance Win32_Process -Filter "ProcessId=$($ids[0])";if($ids[0] -eq $id -or $p.ParentProcessId -eq $id){if($ids[0] -ne $id){Record 'python-demo-listener' $ids[0]};Write-Host 'Isolated Python listening; verify health before running arm';return};throw 'Unexpected Python listener'};Start-Sleep -Seconds 1}
throw 'Python did not listen; state retained for inspection'
