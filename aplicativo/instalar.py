"""Instala e tira a KORA deste computador: o ambiente Python, os atalhos e, so se o dono pedir, ligar com o Windows.

Mostra o plano antes e so age depois do "sim". Tudo fica na conta do dono, sem administrador nem registro do Windows.
Cada coisa criada e anotada em instalacao.json, na pasta de dados do aplicativo, e desinstalar so mexe no que esta
la. O .env, as notas, as escolhas e a senha guardada na janela nunca entram no plano.

Uso: "Instalar KORA.cmd", ou  py -3 aplicativo\\instalar.py [instalar | desinstalar | ligar-com-windows |
nao-ligar-com-windows] [--simular] [--sim]
"""

import argparse
import ctypes
import os
import re
import shutil
import subprocess
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from aplicativo import escolhas, iniciador, windows  # noqa: E402

ANOTACOES = "instalacao.json"
VERSAO_MINIMA = (3, 13)
AMBIENTE = ".venv"
# Fica dentro do ambiente que este instalador cria: se o dono o refizer a mao, ela some, e o novo e dele.
MARCA = "criado-pelo-instalador-da-kora.txt"
# Os numeros do Windows para cada pasta do usuario, seja qual for o idioma ou o lugar dela.
PASTAS_DO_WINDOWS = {
    "Área de Trabalho": "b4bfcc3a-db2c-424c-b029-7fe99a87c641",
    "Menu Iniciar": "a77f5d77-2e2b-44c3-a6a2-aba601054a51",
}
INICIALIZAR = "b97d20bb-f46a-4c97-ba10-5e3608430854"


class NaoDeu(Exception):
    """O motivo, pronto para mostrar ao dono."""


@dataclass
class Passo:
    texto: str
    fazer: Callable[[], None]


@dataclass
class Plano:
    passos: list[Passo] = field(default_factory=list)
    # O que fica como esta, para o dono saber.
    fica: list[str] = field(default_factory=list)


def _pasta_do_windows(numero: str) -> Path:
    pegar = ctypes.WinDLL("shell32").SHGetKnownFolderPath
    caminho = ctypes.c_wchar_p()
    guid = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(numero).bytes_le)
    if pegar(guid, 0, None, ctypes.byref(caminho)) or not caminho.value:
        raise NaoDeu("O Windows não disse onde fica uma das suas pastas. Nada foi mudado.")
    pasta = Path(caminho.value)
    ctypes.WinDLL("ole32").CoTaskMemFree(caminho)
    return pasta


def _powershell() -> Path:
    """Pelo caminho completo: um powershell.exe posto em outra pasta nunca e chamado no lugar."""
    sistema = ctypes.create_unicode_buffer(260)
    ctypes.WinDLL("kernel32").GetSystemDirectoryW(sistema, len(sistema))
    return Path(sistema.value) / "WindowsPowerShell/v1.0/powershell.exe"


def _rodar(comando: list, o_que: str) -> None:
    if subprocess.run(comando, stdin=subprocess.DEVNULL).returncode:
        raise NaoDeu(f"Não consegui {o_que}. O que já foi feito está anotado: dá para tentar de novo ou desinstalar.")


class Instalador:
    def __init__(self, raiz: Path = RAIZ, pastas: dict[str, Path] | None = None, inicializar: Path | None = None):
        self.raiz = raiz
        self.pastas = pastas or {nome: _pasta_do_windows(numero) for nome, numero in PASTAS_DO_WINDOWS.items()}
        self.inicializar = inicializar or _pasta_do_windows(INICIALIZAR)
        self.ambiente = raiz / AMBIENTE

    # --- O que ele criou ---

    @property
    def criado(self) -> dict:
        """Desta pasta da KORA: {"ambiente": bool, "atalhos": [pastas], "com_windows": bool}."""
        anotado = escolhas.ler_json(ANOTACOES).get(str(self.raiz))
        anotado = anotado if isinstance(anotado, dict) else {}
        atalhos = anotado.get("atalhos")
        return {
            "ambiente": anotado.get("ambiente") is True,
            "atalhos": [a for a in atalhos if isinstance(a, str)] if isinstance(atalhos, list) else [],
            "com_windows": anotado.get("com_windows") is True,
        }

    def _anotar(self, **mudanca) -> None:
        novo = {**self.criado, **mudanca}
        todos = escolhas.ler_json(ANOTACOES)
        todos.pop(str(self.raiz), None)
        if any(novo.values()):
            todos[str(self.raiz)] = novo
        escolhas.guardar_json(ANOTACOES, todos)

    # --- Os planos ---

    def instalar(self) -> Plano:
        self._conferir_caminho()
        plano = Plano()
        meu = self.criado["ambiente"] and not self._refeito() and not self._desviado()
        if self.ambiente.exists() and not meu:
            if not (self.ambiente / "Scripts/pythonw.exe").is_file():
                raise NaoDeu(f"A pasta {self.ambiente} já existe, mas está incompleta, e não fui eu que criei. Nada foi mudado.")
            plano.fica.append(f"O ambiente Python em {self.ambiente}: já existia, e não mexo nele.")
        else:
            if not (self.ambiente / "Scripts/pythonw.exe").is_file():
                plano.passos.append(Passo(f"Criar o ambiente Python em {self.ambiente}", self._criar_ambiente))
            plano.passos.append(
                Passo(
                    "Baixar da internet (pypi.org) e instalar nele as bibliotecas de requirements.txt. Demora alguns minutos.",
                    self._instalar_bibliotecas,
                )
            )
        for nome, pasta in self.pastas.items():
            atalho = pasta / "KORA.lnk"
            if atalho.exists():
                plano.fica.append(f"O atalho {atalho}: já existe.")
            else:
                plano.passos.append(Passo(f"Criar o atalho da KORA em: {nome} ({atalho})", lambda p=pasta: self._criar_atalho(p)))
        plano.fica.append("Ligar com o Windows: continua como está. É uma escolha separada.")
        return plano

    def ligar_com_windows(self) -> Plano:
        self._conferir_caminho()
        atalho = self.inicializar / "KORA.lnk"
        if atalho.exists():
            return Plano(fica=[f"O atalho {atalho}: já existe."])
        if not (self.ambiente / "Scripts/pythonw.exe").is_file():
            raise NaoDeu("Instale a KORA antes.")
        return Plano(
            [Passo(f"Criar o atalho que liga a KORA com o Windows, sem abrir a janela ({atalho})", self._criar_com_windows)],
            ["Só funciona com “Continuar ligada e me avisar” escolhido na tela da KORA. Sem isso, ela não liga."],
        )

    def nao_ligar_com_windows(self) -> Plano:
        atalho = self.inicializar / "KORA.lnk"
        if self.criado["com_windows"]:
            return Plano([Passo(f"Tirar o atalho que liga a KORA com o Windows ({atalho})", self._tirar_com_windows)])
        return Plano(fica=["Não fui eu que pus a KORA para ligar com o Windows: não há o que tirar."])

    def desinstalar(self) -> Plano:
        criado, plano = self.criado, Plano()
        if criado["com_windows"]:
            plano.passos += self.nao_ligar_com_windows().passos
        for pasta in criado["atalhos"]:
            texto = f"Tirar o atalho {Path(pasta) / 'KORA.lnk'}"
            plano.passos.append(Passo(texto, lambda p=pasta: self._tirar_atalho(p)))
        refeito = criado["ambiente"] and self._refeito()
        desviado = criado["ambiente"] and self._desviado()
        if criado["ambiente"] and not refeito and not desviado:
            self._conferir_ambiente()
            plano.passos.append(Passo(f"Apagar o ambiente Python que criei em {self.ambiente}", self._apagar_ambiente))
        plano.fica = [
            f"A pasta da KORA ({self.raiz}), com o seu .env: apague você, se quiser.",
            f"Suas escolhas e a senha guardada na janela, em {escolhas.pasta()}.",
            "Suas notas e sua agenda.",
        ]
        if desviado:
            plano.fica.append(f"O ambiente Python em {self.ambiente}: virou um desvio para outra pasta, e não apago nada lá.")
        elif refeito:
            plano.fica.append(f"O ambiente Python em {self.ambiente}: não é mais o que eu criei.")
        elif not criado["ambiente"] and self.ambiente.exists():
            plano.fica.append(f"O ambiente Python em {self.ambiente}: não fui eu que criei.")
        return plano

    # --- Os passos ---

    def _conferir_caminho(self) -> None:
        # O atalho do Windows troca %nome% por outra coisa, e passaria a apontar para o lugar errado.
        if "%" in str(self.raiz):
            raise NaoDeu(
                f"A pasta da KORA ({self.raiz}) tem o sinal % no caminho, e o atalho do Windows não funciona assim. "
                "Mude a pasta de lugar ou de nome e tente de novo. Nada foi mudado."
            )

    def _criar_ambiente(self) -> None:
        if sys.version_info < VERSAO_MINIMA:
            raise NaoDeu("A KORA precisa do Python 3.13 ou mais novo. Instale por python.org e tente de novo.")
        # Antes de criar: se parar no meio, desinstalar tira o pedaco.
        self._anotar(ambiente=True)
        self.ambiente.mkdir(exist_ok=True)
        (self.ambiente / MARCA).write_text("Se este arquivo sumir, desinstalar a KORA deixa esta pasta.\n", encoding="utf-8")
        # O Python do Windows, mesmo se este roteiro estiver rodando dentro de outro ambiente.
        _rodar([getattr(sys, "_base_executable", sys.executable), "-m", "venv", self.ambiente], "criar o ambiente Python")

    def _instalar_bibliotecas(self) -> None:
        comando = [self.ambiente / "Scripts/python.exe", "-m", "pip", "install", "--disable-pip-version-check"]
        _rodar([*comando, "-r", self.raiz / "requirements.txt"], "instalar as bibliotecas")

    def _atalhos(self, pasta: str | Path, *opcoes: str) -> None:
        def aspas(caminho) -> str:
            # Para o PowerShell, as curvas tambem fecham o texto.
            return "'" + re.sub("(['‘’‚‛])", r"\1\1", str(caminho)) + "'"

        roteiro = f"& {aspas(self.raiz / 'aplicativo/atalhos.ps1')} -Pastas {aspas(pasta)} {' '.join(opcoes)}; exit $LASTEXITCODE"
        # So para este comando: a regra de roteiros do Windows continua igual.
        _rodar([_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", roteiro], "mexer no atalho")

    def _criar_atalho(self, pasta: Path) -> None:
        self._atalhos(pasta)
        self._anotar(atalhos=[*self.criado["atalhos"], str(pasta)])

    def _tirar_atalho(self, pasta: str) -> None:
        # atalhos.ps1 confere: um atalho que o dono trocou por outro fica.
        self._atalhos(pasta, "-Desfazer")
        self._anotar(atalhos=[outra for outra in self.criado["atalhos"] if outra != pasta])

    def _criar_com_windows(self) -> None:
        self._atalhos(self.inicializar, "-SemJanela")
        self._anotar(com_windows=True)

    def _tirar_com_windows(self) -> None:
        self._atalhos(self.inicializar, "-SemJanela", "-Desfazer")
        self._anotar(com_windows=False)

    def _desviado(self) -> bool:
        return self.ambiente.is_symlink() or self.ambiente.is_junction()

    def _refeito(self) -> bool:
        return self.ambiente.exists() and not self._desviado() and not (self.ambiente / MARCA).is_file()

    def _conferir_ambiente(self) -> None:
        """Antes de apagar uma pasta inteira: e mesmo o ambiente, no lugar dele e sem desvio para outro."""
        if not self.ambiente.exists():
            return
        if self._desviado() or not (self.ambiente / MARCA).is_file():
            raise NaoDeu(f"A pasta {self.ambiente} não parece mais a que eu criei. Não apaguei nada: confira você.")
        if Path(sys.prefix).resolve() == self.ambiente.resolve():
            raise NaoDeu("Para desinstalar, use o “Instalar KORA.cmd”: este Python é o que seria apagado.")

    def _apagar_ambiente(self) -> None:
        self._conferir_ambiente()
        try:
            if self.ambiente.exists():
                shutil.rmtree(self.ambiente)
        except OSError as erro:
            raise NaoDeu(f"Não consegui apagar {self.ambiente}: algum programa está usando. Feche a KORA e tente de novo.") from erro
        self._anotar(ambiente=False)


def kora_aberta() -> bool:
    trava = windows.reservar(iniciador.nome_da_trava(escolhas.pasta() / "janela"))
    if trava:
        windows.soltar(trava)
    return trava is None


ACOES = {
    "instalar": ("Instalar", Instalador.instalar),
    "desinstalar": ("Desinstalar", Instalador.desinstalar),
    "ligar-com-windows": ("Ligar a KORA junto com o Windows", Instalador.ligar_com_windows),
    "nao-ligar-com-windows": ("Não ligar mais com o Windows", Instalador.nao_ligar_com_windows),
}


def executar(instalador: Instalador, acao: str, simular: bool, sim: bool, perguntar: Callable[[str], str] = input) -> int:
    nome, planejar = ACOES[acao]
    try:
        if acao == "desinstalar" and not simular and kora_aberta():
            raise NaoDeu("A KORA está aberta. Feche a janela e o ícone perto do relógio e tente de novo.")
        plano = planejar(instalador)
        print(f"\n{nome}: {'é isto que eu faria' if simular else 'é isto que vou fazer'}")
        for numero, passo in enumerate(plano.passos, 1):
            print(f"  {numero}. {passo.texto}")
        if not plano.passos:
            print("  Nada a fazer.")
        for texto in plano.fica:
            print(f"  - Fica como está: {texto}" if acao != "ligar-com-windows" else f"  - Atenção: {texto}")
        if simular:
            print("\nEra só uma simulação: nada foi mudado.")
            return 0
        if not plano.passos:
            return 0
        if not sim and perguntar("\nPosso fazer? Digite sim: ").strip().lower() != "sim":
            print("Tudo bem, não mudei nada.")
            return 0
        for numero, passo in enumerate(plano.passos, 1):
            print(f"\n[{numero}/{len(plano.passos)}] {passo.texto}", flush=True)
            passo.fazer()
        print("\nPronto.")
        return 0
    except NaoDeu as erro:
        print(f"\n{erro}")
        return 1


def _escolher(perguntar: Callable[[str], str] = input) -> tuple[str, bool] | None:
    """O menu de quem abriu com dois cliques: (acao, simular)."""
    print("KORA neste computador\n")
    acoes = [(acao, False) for acao in ACOES]
    opcoes = [(nome, acao) for (nome, _), acao in zip(ACOES.values(), acoes, strict=True)]
    opcoes.append(("Só mostrar o que instalar faria, sem mudar nada", ("instalar", True)))
    for numero, (nome, _) in enumerate(opcoes, 1):
        print(f"  {numero}. {nome}")
    resposta = perguntar("\nNúmero (ou Enter para sair): ").strip()
    return opcoes[int(resposta) - 1][1] if resposta in [str(n) for n in range(1, len(opcoes) + 1)] else None


def main() -> int:
    for saida in (sys.stdout, sys.stderr):
        saida.reconfigure(encoding="utf-8", errors="replace")
    leitor = argparse.ArgumentParser(description="Instala ou tira a KORA deste computador.")
    leitor.add_argument("acao", nargs="?", choices=ACOES)
    leitor.add_argument("--simular", action="store_true", help="só mostra o que faria")
    leitor.add_argument("--sim", action="store_true", help="faz sem perguntar")
    pedido = leitor.parse_args()
    if pedido.acao:
        return executar(Instalador(), pedido.acao, pedido.simular, pedido.sim)
    escolhida = _escolher()
    return executar(Instalador(), escolhida[0], pedido.simular or escolhida[1], False) if escolhida else 0


if __name__ == "__main__":
    os.chdir(RAIZ)
    sys.exit(main())
