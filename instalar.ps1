# Configura os comandos globais 'controles' e 'ds4bat' no PATH do usuário
# e cria o atalho 'Controles PS4' na Área de Trabalho.

$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BinDir = Join-Path $ProjectDir "bin"
$AppPy = Join-Path $ProjectDir "app.py"
$IconPath = Join-Path $ProjectDir "assets\app_icon.ico"

# Garante que os ícones existam
if (-not (Test-Path $IconPath)) {
    python (Join-Path $ProjectDir "generate_assets.py")
}

# 1. Adiciona bin\ ao PATH do usuário (removendo caminhos antigos caso a pasta tenha sido movida)
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
$Parts = @()
if ($UserPath) {
    $Parts = $UserPath -split ';' | Where-Object {
        $_ -and $_.Trim() -ne "" -and ($_ -notlike "*\ds4-battery*\bin*")
    }
}

$NewPath = ($Parts + $BinDir) -join ';'
[Environment]::SetEnvironmentVariable("Path", $NewPath, "User")
Write-Host "[OK] Comando global configurado no PATH: $BinDir" -ForegroundColor Green

# 2. Cria atalho clicável na Área de Trabalho com ícone do DualShock 4
$Pythonw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $Pythonw) { $Pythonw = "pythonw.exe" }

$DesktopDir = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopDir "Controles PS4.lnk"

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $Pythonw
$Shortcut.Arguments = "`"$AppPy`""
$Shortcut.WorkingDirectory = $ProjectDir
$Shortcut.Description = "Ver porcentagem de bateria dos controles DualShock 4"
if (Test-Path $IconPath) {
    $Shortcut.IconLocation = "$IconPath,0"
}
$Shortcut.Save()
Write-Host "[OK] Atalho criado na Area de Trabalho: $ShortcutPath" -ForegroundColor Green

Write-Host ""
Write-Host "Tudo pronto! Voce pode usar:" -ForegroundColor White
Write-Host "  - Clique no atalho 'Controles PS4' na Area de Trabalho" -ForegroundColor Gray
Write-Host "  - Pressione Win + R e digite 'controles' ou 'ds4bat'" -ForegroundColor Gray
Write-Host "  - Digite 'controles' ou 'controles --cli' no Terminal" -ForegroundColor Gray
