# Cria o atalho da KORA na Area de Trabalho e no Menu Iniciar. Para tirar: -Desfazer
# -Pastas diz onde (o instalar.py usa). -SemJanela e o atalho que liga com o Windows, so com o icone perto do relogio.
param(
    [switch]$Desfazer,
    [switch]$SemJanela,
    [string[]]$Pastas = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
)
$ErrorActionPreference = 'Stop'
$raiz = Split-Path $PSScriptRoot
$python = Join-Path $raiz '.venv\Scripts\pythonw.exe'
$iniciador = Join-Path $PSScriptRoot 'iniciador.py'
$argumentos = "`"$iniciador`""
if ($SemJanela) { $argumentos += ' --sem-janela' }
if (-not $Desfazer -and $raiz.Contains('%')) { "A pasta da KORA tem o sinal % no caminho, e o atalho nao funcionaria: $raiz"; exit 1 }
if (-not $Desfazer -and -not (Test-Path -LiteralPath $python)) { "Nao achei $python"; exit 1 }
$shell = New-Object -ComObject WScript.Shell
foreach ($pasta in $Pastas) {
    $atalho = Join-Path $pasta 'KORA.lnk'
    # Nunca mexe em um atalho com o mesmo nome que nao seja o nosso.
    if ((Test-Path -LiteralPath $atalho) -and $shell.CreateShortcut($atalho).Arguments -ne $argumentos) {
        "Ja existe outro atalho em $atalho; deixei como estava."
        continue
    }
    if ($Desfazer) {
        if (Test-Path -LiteralPath $atalho) { Remove-Item -LiteralPath $atalho -Confirm:$false; "Tirei $atalho" }
        continue
    }
    $novo = $shell.CreateShortcut($atalho)
    $novo.TargetPath = $python
    $novo.Arguments = $argumentos
    $novo.WorkingDirectory = $raiz
    $novo.IconLocation = "$(Join-Path $PSScriptRoot 'kora.ico'),0"
    $novo.Description = 'KORA neste computador'
    $novo.Save()
    "Criei $atalho"
}
