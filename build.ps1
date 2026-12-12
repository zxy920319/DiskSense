$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!(Test-Path -LiteralPath 'node_modules/pnpm/bin/pnpm.cjs')) {throw 'Install dependencies with npm.cmd install --ignore-scripts first'}
python -B -c "from disksense.widgets import icon;icon().save('disksense.ico')"
if ($LASTEXITCODE -ne 0) {throw 'Icon generation failed'}
python -B -m PyInstaller --noconfirm --onefile --windowed --name DiskSense --icon disksense.ico --add-data "disksense/*.json;disksense" --add-data "node_modules/pnpm;vendor/pnpm" --hidden-import pystray._win32 start.py
if ($LASTEXITCODE -ne 0) {throw 'Build failed'}
