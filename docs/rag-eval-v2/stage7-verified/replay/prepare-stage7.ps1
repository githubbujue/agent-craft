param([Parameter(Mandatory)][string]$ProjectRoot,[Parameter(Mandatory)][string]$WorkDir,[Parameter(Mandatory)][string]$CorpusDir)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $ProjectRoot).Path
$corpus=(Resolve-Path -LiteralPath $CorpusDir).Path
$py=Join-Path $root 'python-service\venv\Scripts\python.exe'
$source=Join-Path $PSScriptRoot 'stage7_upload.py'
foreach($f in @('manifest.json','benchmark_questions.json','canonical_sources.json','upload')){if(!(Test-Path -LiteralPath (Join-Path $corpus $f))){throw 'Incomplete Stage7 synthetic corpus'}}
# Validate checksums, supported extensions, source_set and duplicates before making any workspace.
& $py $source --corpus $corpus --plan
if($LASTEXITCODE -ne 0){throw 'Stage7 corpus plan failed'}
$prepare=Join-Path $root 'docs\demo-knowledge-base\scripts\prepare-demo.ps1'
& $prepare -ProjectRoot $root -WorkDir $WorkDir
if($LASTEXITCODE -ne 0){throw 'Isolated workspace preparation failed'}
$work=(Resolve-Path -LiteralPath $WorkDir).Path
$dest=Join-Path $work 'stage7-corpus'
New-Item -ItemType Directory -Path $dest|Out-Null
foreach($f in @('manifest.json','benchmark_questions.json','canonical_sources.json')){
 Copy-Item -LiteralPath (Join-Path $corpus $f) -Destination (Join-Path $dest $f)
}
# Copy manifest-listed trusted synthetic upload files only; no provider configuration or index.
New-Item -ItemType Directory -Path (Join-Path $dest 'upload')|Out-Null
$m=Get-Content -LiteralPath (Join-Path $corpus 'manifest.json') -Raw | ConvertFrom-Json
foreach($r in $m.files){
 $name=[string]$r.file
 if(!$name -or [IO.Path]::GetFileName($name) -ne $name){throw 'Expected flat synthetic file name'}
 $p=Join-Path $corpus "upload\$name"
 if((Get-Item -LiteralPath $p).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Unexpected reparse file'}
 Copy-Item -LiteralPath $p -Destination (Join-Path $dest "upload\$name")
}
Copy-Item -LiteralPath $source -Destination (Join-Path $work 'stage7_upload.py')
& $py (Join-Path $work 'stage7_upload.py') --corpus $dest --plan
if($LASTEXITCODE -ne 0){throw 'Copied corpus verification failed'}
Write-Host 'Stage7 workspace prepared; no services started and no provider calls.'
