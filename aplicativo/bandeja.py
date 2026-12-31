"""O icone da KORA perto do relogio do Windows: mostra que ela esta ligada, avisa, abre e desliga. So ctypes.

Quem usa precisa atender as mensagens na mesma linha de execucao (ver windows.acompanhar).
"""

import ctypes
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

_u = ctypes.WinDLL("user32", use_last_error=True)
_s = ctypes.WinDLL("shell32", use_last_error=True)
_k = ctypes.WinDLL("kernel32", use_last_error=True)

_PROCEDIMENTO = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _Classe(ctypes.Structure):
    _fields_ = [
        ("estilo", wintypes.UINT), ("procedimento", _PROCEDIMENTO), ("_a", ctypes.c_int), ("_b", ctypes.c_int),
        ("programa", wintypes.HINSTANCE), ("icone", wintypes.HICON), ("cursor", wintypes.HANDLE),
        ("fundo", wintypes.HBRUSH), ("menu", wintypes.LPCWSTR), ("nome", wintypes.LPCWSTR),
    ]  # fmt: skip


class Dados(ctypes.Structure):
    """NOTIFYICONDATAW."""

    _fields_ = [
        ("tamanho", wintypes.DWORD), ("janela", wintypes.HWND), ("numero", wintypes.UINT), ("partes", wintypes.UINT),
        ("mensagem", wintypes.UINT), ("icone", wintypes.HICON), ("dica", wintypes.WCHAR * 128),
        ("estado", wintypes.DWORD), ("mascara", wintypes.DWORD), ("texto", wintypes.WCHAR * 256),
        ("versao", wintypes.UINT), ("titulo", wintypes.WCHAR * 64), ("tipo", wintypes.DWORD),
        ("guid", ctypes.c_byte * 16), ("icone_do_aviso", wintypes.HICON),
    ]  # fmt: skip


_k.GetModuleHandleW.restype = wintypes.HMODULE
_k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_u.RegisterClassW.argtypes = [ctypes.POINTER(_Classe)]
_u.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
_u.CreateWindowExW.restype = wintypes.HWND
_u.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p,
]  # fmt: skip
_u.DefWindowProcW.restype = ctypes.c_ssize_t
_u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u.DestroyWindow.argtypes = _u.SetForegroundWindow.argtypes = [wintypes.HWND]
_u.LoadImageW.restype = wintypes.HANDLE
_u.LoadImageW.argtypes = [
    wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT,
]  # fmt: skip
_u.DestroyIcon.argtypes = [wintypes.HICON]
_u.CreatePopupMenu.restype = wintypes.HMENU
_u.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
_u.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, *[ctypes.c_int] * 3, wintypes.HWND, ctypes.c_void_p]
_u.DestroyMenu.argtypes = [wintypes.HMENU]
_u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
_s.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(Dados)]

POR, MUDAR, TIRAR = 0, 1, 2
COM_MENSAGEM, COM_ICONE, COM_DICA, COM_AVISO = 1, 2, 4, 16
# O icone da KORA no aviso, e nada quando o Windows esta em "Nao incomodar" logo depois de ligar.
AVISO_DA_KORA, RESPEITAR_SILENCIO = 0x04, 0x80
DO_ICONE = 0x8001  # WM_APP + 1
CLIQUE, CLIQUE_DIREITO, CLIQUE_NO_AVISO = 0x0202, 0x0205, 0x0405
MENU_TEXTO, MENU_LINHA = 0x0000, 0x0800
# Devolve o item escolhido, em vez de mandar uma mensagem.
MENU_DEVOLVE = 0x0100 | 0x0080 | 0x0002
CLASSE = "KORA.Bandeja"


class Bandeja:
    """`itens` e o menu do botao direito: (texto, o que fazer), ou None para uma linha."""

    def __init__(self, icone: Path, dica: str, ao_abrir: Callable[[], None], itens: list[tuple[str, Callable] | None]):
        self.ao_abrir = ao_abrir
        self.itens = itens
        self.dica = dica
        self.programa = _k.GetModuleHandleW(None)
        self.barra_voltou = _u.RegisterWindowMessageW("TaskbarCreated")
        # Guardado aqui: se o Python o soltasse, o Windows chamaria um endereco que nao existe mais.
        self.procedimento = _PROCEDIMENTO(self._receber)
        classe = _Classe(procedimento=self.procedimento, programa=self.programa, nome=CLASSE)
        if not _u.RegisterClassW(ctypes.byref(classe)):
            raise ctypes.WinError(ctypes.get_last_error())
        # Uma janela comum, nunca mostrada: a barra de tarefas so avisa que voltou para janelas assim.
        self.janela = _u.CreateWindowExW(0, CLASSE, "KORA", 0, 0, 0, 0, 0, None, None, self.programa, None)
        self.icone = self._carregar(icone)
        self._por()

    def _carregar(self, icone: Path) -> int | None:
        return _u.LoadImageW(None, str(icone), 1, 0, 0, 0x10 | 0x40)  # de um arquivo, no tamanho do Windows

    def _dados(self, partes: int, **resto) -> Dados:
        dados = Dados(janela=self.janela, numero=1, partes=partes, mensagem=DO_ICONE, icone=self.icone, **resto)
        dados.tamanho = ctypes.sizeof(dados)
        return dados

    def _mandar(self, acao: int, dados: Dados) -> bool:
        return bool(_s.Shell_NotifyIconW(acao, ctypes.byref(dados)))

    def _por(self) -> None:
        dados = self._dados(COM_MENSAGEM | COM_ICONE | COM_DICA, dica=self.dica)
        # Com pressa, o Windows as vezes poe o icone e diz que nao: ai so mudar funciona.
        self.posto = self._mandar(POR, dados) or self._mandar(MUDAR, dados)

    def garantir(self) -> None:
        """Ao ligar com o Windows, a barra pode ainda nao responder: sem insistir, a KORA ficaria ligada sem sinal."""
        if not self.posto:
            self._por()

    def mudar(self, dica: str, icone: Path) -> bool:
        """True se o Windows esta mostrando o novo."""
        novo = self._carregar(icone)
        if not novo:
            return False
        self.dica = dica
        antigo, self.icone = self.icone, novo
        mostrou = self._mandar(MUDAR, self._dados(COM_ICONE | COM_DICA, dica=dica))
        if antigo:
            _u.DestroyIcon(antigo)
        return mostrou

    def avisar(self, titulo: str, texto: str) -> None:
        tipo = AVISO_DA_KORA | RESPEITAR_SILENCIO
        self._mandar(MUDAR, self._dados(COM_AVISO, titulo=titulo[:63], texto=texto[:255], tipo=tipo))

    def fechar(self) -> None:
        self._mandar(TIRAR, self._dados(0))
        _u.DestroyWindow(self.janela)
        _u.UnregisterClassW(CLASSE, self.programa)
        if self.icone:
            _u.DestroyIcon(self.icone)

    def _receber(self, janela: int, mensagem: int, w: int, l: int) -> int:
        if mensagem == DO_ICONE:
            if l in (CLIQUE, CLIQUE_NO_AVISO):
                self.ao_abrir()
            elif l == CLIQUE_DIREITO:
                self._menu()
            return 0
        if mensagem == self.barra_voltou:
            # O Explorer reiniciou e esqueceu os icones.
            self._por()
            return 0
        return _u.DefWindowProcW(janela, mensagem, w, l)

    def _menu(self) -> None:
        menu = _u.CreatePopupMenu()
        for numero, item in enumerate(self.itens, 1):
            _u.AppendMenuW(menu, MENU_TEXTO if item else MENU_LINHA, numero, item[0] if item else None)
        onde = wintypes.POINT()
        _u.GetCursorPos(ctypes.byref(onde))
        # Sem isto, o menu nao fecha ao clicar fora dele.
        _u.SetForegroundWindow(self.janela)
        escolhido = _u.TrackPopupMenu(menu, MENU_DEVOLVE, onde.x, onde.y, 0, self.janela, None)
        _u.DestroyMenu(menu)
        if escolhido:
            self.itens[escolhido - 1][1]()
