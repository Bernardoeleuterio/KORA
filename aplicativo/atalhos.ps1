# Cria o atalho da KORA na Area de Trabalho e no Menu Iniciar. Para tirar: -Desfazer
# -Pastas so serve para testar em outro lugar.
param(
    [switch]$Desfazer,
    [string[]]$Pastas = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
)
$ErrorActionPreference = 'Stop'
$raiz = Split-Path $PSScriptRoot
$python = Join-Path $raiz '.venv\Scripts\pythonw.exe'
$iniciador = Join-Path $PSScriptRoot 'iniciador.py'
if (-not $Desfazer -and -not (Test-Path -LiteralPath $python)) { "Nao achei $python"; exit 1 }
$shell = New-Object -ComObject WScript.Shell
foreach ($pasta in $Pastas) {
    $atalho = Join-Path $pasta 'KORA.lnk'
    # Nunca mexe em um atalho com o mesmo nome que nao seja o nosso.
    if ((Test-Path -LiteralPath $atalho) -and $shell.CreateShortcut($atalho).Arguments -ne "`"$iniciador`"") {
        "Ja existe outro atalho em $atalho; deixei como estava."
        continue
    }
    if ($Desfazer) {
        if (Test-Path -LiteralPath $atalho) { Remove-Item -LiteralPath $atalho -Confirm:$false; "Tirei $atalho" }
        continue
    }
    $novo = $shell.CreateShortcut($atalho)
    $novo.TargetPath = $python
    $novo.Arguments = "`"$iniciador`""
    $novo.WorkingDirectory = $raiz
    $novo.IconLocation = "$(Join-Path $PSScriptRoot 'kora.ico'),0"
    $novo.Description = 'KORA neste computador'
    $novo.Save()
    "Criei $atalho"
}
