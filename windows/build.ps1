param([string]$Version = "1.1.0-beta")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot; $b = Join-Path $root "build"; $pkg = Join-Path $b "pkg"
Remove-Item $b -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force "$pkg\python","$pkg\app","$pkg\bin","$pkg\site-packages","$b\dl" | Out-Null
function Get-File($url, $out) { Write-Host "Baixando $url"; Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing }

Get-File "https://www.python.org/ftp/python/3.12.8/python-3.12.8-embed-amd64.zip" "$b\dl\py.zip"
Expand-Archive -Path "$b\dl\py.zip" -DestinationPath "$pkg\python"
Set-Content "$pkg\python\python312._pth" "python312.zip`n.`n..\app`n..\site-packages"

python -m pip install --quiet --target "$pkg\site-packages" --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp --abi cp312 "fastapi>=0.115,<1" "uvicorn>=0.30,<1" python-multipart "cryptography>=42" psutil
if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar as dependências Python (precisa de Python 3 com pip no PATH)." }

Copy-Item "$root\app\*" "$pkg\app" -Recurse
Copy-Item "$PSScriptRoot\main.py" "$pkg\app\main.py"
& "$pkg\python\python.exe" -m compileall -b -q "$pkg\app"
Get-ChildItem "$pkg\app" -Filter *.py | Where-Object { $_.Name -ne "main.py" } | Remove-Item

Get-File "https://github.com/bluenviron/mediamtx/releases/download/v1.12.3/mediamtx_v1.12.3_windows_amd64.zip" "$b\dl\mtx.zip"
Expand-Archive -Path "$b\dl\mtx.zip" -DestinationPath "$b\dl\mtx"
Copy-Item "$b\dl\mtx\mediamtx.exe" "$pkg\bin"
Copy-Item "$b\dl\mtx\LICENSE" "$pkg\bin\LICENSE-mediamtx.txt" -ErrorAction SilentlyContinue

Get-File "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip" "$b\dl\ff.zip"
Expand-Archive -Path "$b\dl\ff.zip" -DestinationPath "$b\dl\ff"
$f = Get-ChildItem "$b\dl\ff" -Directory | Select-Object -First 1
Copy-Item "$($f.FullName)\bin\ffmpeg.exe","$($f.FullName)\bin\ffprobe.exe" "$pkg\bin"
Copy-Item "$($f.FullName)\LICENSE.txt" "$pkg\bin\LICENSE-ffmpeg.txt" -ErrorAction SilentlyContinue

Get-File "https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe" "$pkg\RTSPStudio.exe"
Copy-Item "$PSScriptRoot\RTSPStudio.xml" "$pkg\RTSPStudio.xml"

$iscc = $null
foreach ($v in "7","6") { foreach ($pf in "${env:ProgramFiles(x86)}", "$env:ProgramFiles", "$env:LOCALAPPDATA\Programs") { $c = "$pf\Inno Setup $v\ISCC.exe"; if (-not $iscc -and (Test-Path $c)) { $iscc = $c } } }
if (-not $iscc) { throw "Inno Setup (6 ou 7) não encontrado. Instale em https://jrsoftware.org/isinfo.php" }
& $iscc "/DVersion=$Version" "$PSScriptRoot\installer.iss"
if ($LASTEXITCODE -ne 0) { throw "Falha ao gerar o instalador." }
Write-Host "`nPronto: $root\dist\RTSP-Studio-Setup-$Version.exe"
