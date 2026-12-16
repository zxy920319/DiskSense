$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!(Test-Path -LiteralPath 'node_modules/pnpm/bin/pnpm.cjs')) {throw 'Install dependencies with npm.cmd install --ignore-scripts first'}
python -B -c "from witchup_vault.widgets import icon;icon().save('WitchupVault.ico')"
if ($LASTEXITCODE -ne 0) {throw 'Icon generation failed'}
python -B -m PyInstaller --noconfirm --onefile --windowed --name "Witchup Vault" --icon WitchupVault.ico --add-data "witchup_vault/*.json;witchup_vault" --add-data "witchup_vault/brand.png;witchup_vault" --add-data "node_modules/pnpm;vendor/pnpm" --hidden-import pystray._win32 --exclude-module numpy --exclude-module scipy --exclude-module matplotlib --exclude-module torch --exclude-module pandas --exclude-module pytest start.py
if ($LASTEXITCODE -ne 0) {throw 'Build failed'}

Copy-Item -LiteralPath 'dist/Witchup Vault.exe' -Destination (Join-Path $PSScriptRoot 'Witchup Vault.exe') -ErrorAction Stop
