param([int]$Port = 8000)
$ErrorActionPreference = 'Stop'
$ProjectDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $ProjectDirectory
$PythonExecutable = Join-Path $ProjectDirectory '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $PythonExecutable)) {
    Write-Host 'Creating a local Python environment...'
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m venv .venv }
    elseif (Get-Command python -ErrorAction SilentlyContinue) { & python -m venv .venv }
    else { throw 'Install Python 3.11 or newer from python.org, then run start.bat again.' }
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
}
& $PythonExecutable -m pip install --disable-pip-version-check -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Check your internet connection.' }
if (-not (Test-Path -LiteralPath (Join-Path $ProjectDirectory 'instance/restaurant.sqlite3'))) {
    & $PythonExecutable -m flask --app app seed-demo
    if ($LASTEXITCODE -ne 0) { throw 'Database initialization failed.' }
}
Write-Host ''
Write-Host "Open http://127.0.0.1:$Port in your browser."
Write-Host 'Demo admin: admin@demo.local / Demo123!'
Write-Host 'Stop the server with Ctrl+C.'
& $PythonExecutable -m uvicorn app:asgi_app --host 127.0.0.1 --port $Port --lifespan off
if ($LASTEXITCODE -ne 0) { throw 'The server stopped with an error. Check whether the port is already in use.' }
