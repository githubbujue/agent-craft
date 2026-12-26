[CmdletBinding()]
param([Parameter(Mandatory)][string]$ProjectRoot,[Parameter(Mandatory)][string]$WorkDir)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $ProjectRoot).Path
$work=[IO.Path]::GetFullPath($WorkDir)
if(Test-Path -LiteralPath $work){throw 'Choose a new, nonexistent work directory.'}
if($work.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase) -or $root.StartsWith($work+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Work directory must be outside project tree.'}
$parent=(Resolve-Path -LiteralPath (Split-Path $work -Parent)).Path
$work=Join-Path $parent (Split-Path $work -Leaf)
if($work.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Resolved work directory must be outside project'}
if((Get-Item -LiteralPath $parent).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Work parent must not be a junction.'}
$jar=Join-Path $root 'target\ai-knowledge-system-0.0.1-SNAPSHOT.jar';$corpus=Join-Path $root 'docs\demo-knowledge-base'
foreach($x in @($jar,(Join-Path $root 'python-service\venv\Scripts\python.exe'),(Join-Path $root 'frontend\node_modules\vite\bin\vite.js'),(Join-Path $corpus 'manifest.json'),(Join-Path $corpus 'benchmark_questions.json'),(Join-Path $corpus 'upload'))){if(!(Test-Path -LiteralPath $x)){throw 'Required prebuilt runtime or corpus missing.'}}
New-Item -ItemType Directory -Path $work|Out-Null
foreach($d in @('python-service','frontend','corpus','.secrets','java-uploads','chat-temp','py-temp')){New-Item -ItemType Directory -Path (Join-Path $work $d)|Out-Null}
# Only source file types, no production .env/index/venv/logs. Frontend dependencies are shared read-only in intent.
foreach($dir in @('api','core','intent','tools','workflows')){
 $src=Join-Path $root "python-service\$dir";$dest=Join-Path $work "python-service\$dir"
 foreach($f in Get-ChildItem -LiteralPath $src -Recurse -File -Filter '*.py'){
  if($f.Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Unexpected reparse source.'}
  $rel=$f.FullName.Substring($src.Length+1);$target=Join-Path $dest $rel
  New-Item -ItemType Directory -Path (Split-Path $target -Parent) -Force|Out-Null;Copy-Item -LiteralPath $f.FullName -Destination $target
 }
}
Copy-Item -LiteralPath (Join-Path $root 'python-service\main.py') -Destination (Join-Path $work 'python-service\main.py')
Copy-Item -LiteralPath $jar -Destination (Join-Path $work 'agentcraft-demo.jar')
Copy-Item -LiteralPath (Join-Path $root 'frontend\src') -Destination (Join-Path $work 'frontend\src') -Recurse
foreach($name in @('package.json','index.html')){Copy-Item -LiteralPath (Join-Path $root "frontend\$name") -Destination (Join-Path $work "frontend\$name")}
New-Item -ItemType Junction -Path (Join-Path $work 'frontend\node_modules') -Target (Join-Path $root 'frontend\node_modules')|Out-Null
$cfg=@"
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
const demoOrigin = proxy => proxy.on('proxyReq', (p, req) => { if (req.headers.origin === 'http://127.0.0.1:13000') p.setHeader('Origin','http://127.0.0.1:3000') })
export default defineConfig({ plugins:[react()], cacheDir:'./.vite-cache', server:{host:'127.0.0.1',port:13000,strictPort:true,proxy:{
 '/api/memory':{target:'http://127.0.0.1:18001',changeOrigin:true,configure:demoOrigin},
 '/api':{target:'http://127.0.0.1:18081',changeOrigin:true,configure:demoOrigin}
}}})
"@
[IO.File]::WriteAllText((Join-Path $work 'frontend\vite.config.js'),$cfg,[Text.UTF8Encoding]::new($false))
foreach($name in @('manifest.json','benchmark_questions.json','upload')){Copy-Item -LiteralPath (Join-Path $corpus $name) -Destination (Join-Path $work "corpus\$name") -Recurse}
foreach($name in @('init_isolated.py','launch_demo_python.py','upload_demo.py','benchmark_rag.py','matched_retrieval.py','diagnose_retrieval_threshold.py','threshold_answer_sensitivity.py','benchmark_sse.py','benchmark_sse_README.md','sse_fault_app.py','test_sse_fault.py')){Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination (Join-Path $work $name)}
& (Join-Path $root 'python-service\venv\Scripts\python.exe') -c 'from pathlib import Path;import secrets,sys;p=Path(sys.argv[1]);p.write_text(secrets.token_urlsafe(32)+chr(10),encoding="ascii")' (Join-Path $work '.secrets\internal-token')
if($LASTEXITCODE -ne 0){throw 'Failed to generate synthetic internal token'}
# Only fictional fixture key, not official key. Keep logs/private state local.
[IO.File]::WriteAllText((Join-Path $work '.secrets\jwt-secret.local'),'agentcraft-synthetic-demo-signing-key-0123456789ABCDEF'+[char]10,[Text.UTF8Encoding]::new($false))
@{kind='agentcraft-isolated-demo-v1';project=$root;work=$work}|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $work 'demo-workspace.json') -Encoding UTF8
Write-Host 'Prepared new isolated workspace. No services started. Do not recursively remove frontend/node_modules junction.'
