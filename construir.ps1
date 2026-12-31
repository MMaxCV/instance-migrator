# Genera dist\MigradorInstancias-<versión>-windows-x64.zip y su .sha256
param([ValidatePattern('^([\w.-]+/[\w.-]+)?$')][string]$Repositorio = '')
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
Set-Location $PSScriptRoot

$py = '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { python -m venv .venv }
# Se reinstalan siempre: pip no comprueba los hashes de lo que ya está instalado.
& $py -m pip install -q --disable-pip-version-check --force-reinstall --no-deps --only-binary :all: `
    --require-hashes -r requirements-build.txt
& $py -m pip check
& $py -B -m unittest pruebas

# Se compila una copia, para poner el repositorio sin modificar el código fuente.
$tmp = 'build\fuente'
if (Test-Path build) { Remove-Item build -Recurse -Force }
New-Item -ItemType Directory $tmp | Out-Null
Copy-Item nucleo.py, textos.py, migrador.pyw, icono.ico $tmp
$codigo = Get-Content "$tmp\nucleo.py" -Raw
$version = [regex]::Match($codigo, '(?m)^VERSION = "([\d.]+)"').Groups[1].Value
if ($Repositorio) {
    $codigo = $codigo -replace '(?m)^REPOSITORIO = ".*"', "REPOSITORIO = `"$Repositorio`""
    Set-Content "$tmp\nucleo.py" $codigo -NoNewline
} elseif ($codigo -match '(?m)^REPOSITORIO = ""') {
    Write-Warning 'Sin -Repositorio: antes de publicar, compila indicando usuario/proyecto.'
}

$v = ($version -split '\.') + '0' -join ', '
@"
VSVersionInfo(ffi=FixedFileInfo(filevers=($v), prodvers=($v)), kids=[
  StringFileInfo([StringTable('0C0A04B0', [
    StringStruct('FileDescription', 'Migrador de instancias para MultiMC (no oficial)'),
    StringStruct('ProductName', 'Migrador de instancias para MultiMC'),
    StringStruct('FileVersion', '$version'), StringStruct('ProductVersion', '$version'),
    StringStruct('LegalCopyright', 'Licencia MIT')])]),
  VarFileInfo([VarStruct('Translation', [0x0C0A, 1200])])])
"@ | Set-Content build\version.txt

$nombre = 'MigradorInstancias'
if (Test-Path "dist\$nombre") { Remove-Item "dist\$nombre" -Recurse -Force }
& $py -m PyInstaller --noconfirm --clean --windowed --onedir --noupx --log-level WARN --name $nombre `
    --icon "$PSScriptRoot\icono.ico" --add-data "$PSScriptRoot\icono.ico;." --add-data "$PSScriptRoot\idiomas;idiomas" `
    --version-file "$PSScriptRoot\build\version.txt" --specpath build --workpath build\pyi "$tmp\migrador.pyw"

$base = & $py -c 'import sys; print(sys.base_prefix)'
Copy-Item LICENSE "dist\$nombre\LICENCIA.txt"
Copy-Item "$base\LICENSE.txt" "dist\$nombre\LICENCIA-PYTHON.txt"
$zip = "dist\$nombre-$version-windows-x64.zip"
Compress-Archive "dist\$nombre" $zip -Force
$hash = (Get-FileHash $zip).Hash.ToLower()
Set-Content "$zip.sha256" "$hash  $(Split-Path $zip -Leaf)"
"$zip  $([math]::Round((Get-Item $zip).Length / 1MB, 1)) MB  $hash"
