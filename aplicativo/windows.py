"""O que o aplicativo pede ao Windows: janelas, atalho de teclado, copia unica e o sinal de encerrar. So ctypes."""

import ctypes
import uuid
from ctypes import wintypes

_u = ctypes.WinDLL("user32", use_last_error=True)
_k = ctypes.WinDLL("kernel32", use_last_error=True)

_CADA_JANELA = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_k.CreateMutexW.restype = _k.CreateEventW.restype = _k.OpenEventW.restype = _k.OpenProcess.restype = wintypes.HANDLE
_k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
_k.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_k.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k.SetEvent.argtypes = _k.CloseHandle.argtypes = [wintypes.HANDLE]
_k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_k.WaitForMultipleObjects.argtypes = [
    wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.BOOL, wintypes.DWORD,
]  # fmt: skip
_u.FindWindowExW.restype = wintypes.HWND
_u.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
_u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_u.EnumWindows.argtypes = [_CADA_JANELA, wintypes.LPARAM]
_u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_u.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
_u.SetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE]
_u.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
_u.GetPropW.restype = wintypes.HANDLE
_u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
_u.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
_u.SetTimer.restype = ctypes.c_size_t
_u.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
_u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_u.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_u.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
_u.GetForegroundWindow.restype = wintypes.HWND
for _funcao in (_u.IsWindow, _u.IsWindowVisible, _u.IsIconic, _u.SetForegroundWindow):
    _funcao.argtypes = [wintypes.HWND]

JA_EXISTE = 183
SINCRONIZAR = 0x00100000
MUDAR_EVENTO = 0x0002
PARA_SEMPRE = 0xFFFFFFFF
SO_MENSAGENS = wintypes.HWND(-3)
WM_CLOSE, WM_TIMER, WM_HOTKEY = 0x0010, 0x0113, 0x0312
# Nao dispara de novo com a tecla segurada.
ALT, CTRL, SEM_REPETIR = 0x0001, 0x0002, 0x4000
MARCA = "KORA.Aplicativo.Porta"


# --- Copia unica e sinal de encerrar ---


def reservar(nome: str) -> int | None:
    """A trava deste nome, ou None se outra copia do aplicativo ja esta com ela. Some sozinha com o processo."""
    trava = _k.CreateMutexW(None, True, f"Local\\{nome}")
    if ctypes.get_last_error() != JA_EXISTE:
        return trava
    _k.CloseHandle(trava)
    return None


def criar_chamado(nome: str) -> int:
    """Por ele, abrir a KORA de novo pelo atalho chega a copia que ja esta ligada, mesmo sem janela."""
    return _k.CreateEventW(None, False, False, f"Local\\{nome}-abrir")


def chamar(nome: str) -> None:
    # Quem o dono acabou de abrir e este processo: sem isto, a janela da outra copia ficaria atras.
    _u.AllowSetForegroundWindow(PARA_SEMPRE)
    chamado = _k.OpenEventW(MUDAR_EVENTO, False, f"Local\\{nome}-abrir")
    if chamado:
        _k.SetEvent(chamado)
        _k.CloseHandle(chamado)


def chamaram(chamado: int) -> bool:
    return _k.WaitForSingleObject(chamado, 0) == 0


def soltar(alca: int) -> None:
    _k.CloseHandle(alca)


def criar_sinal(iniciador: int) -> int:
    return _k.CreateEventW(None, True, False, f"Local\\KORA-fim-{iniciador}")


def dar_sinal(sinal: int) -> None:
    _k.SetEvent(sinal)


def esperar_fim(iniciador: int) -> None:
    """Volta quando o iniciador der o sinal ou deixar de existir."""
    esperas = [
        _k.OpenEventW(SINCRONIZAR, False, f"Local\\KORA-fim-{iniciador}"),
        _k.OpenProcess(SINCRONIZAR, False, iniciador),
    ]
    if all(esperas):
        _k.WaitForMultipleObjects(2, (wintypes.HANDLE * 2)(*esperas), False, PARA_SEMPRE)


# --- Janelas ---


def janelas_do_perfil(perfil: str) -> set[int]:
    """As janelas do Edge que usa este perfil. Ele se anuncia numa janela escondida com o caminho do perfil no titulo."""
    aviso = _u.FindWindowExW(SO_MENSAGENS, None, "Chrome_MessageWindow", perfil)
    dono, outro, achadas = wintypes.DWORD(), wintypes.DWORD(), set()
    if not aviso or not _u.GetWindowThreadProcessId(aviso, ctypes.byref(dono)):
        return achadas

    @_CADA_JANELA
    def ver(janela, _):
        classe = ctypes.create_unicode_buffer(64)
        _u.GetWindowThreadProcessId(janela, ctypes.byref(outro))
        if outro.value == dono.value and _u.IsWindowVisible(janela):
            _u.GetClassNameW(janela, classe, 64)
            if classe.value.startswith("Chrome_WidgetWin"):
                achadas.add(janela)
        return True

    _u.EnumWindows(ver, 0)
    return achadas


def marcar(janela: int, porta: int) -> None:
    """Separa a janela da KORA das que um link abriu no mesmo perfil."""
    _u.SetPropW(janela, MARCA, porta)


def janela_da_kora(perfil: str) -> tuple[int, int] | None:
    """(janela, porta) da janela da KORA aberta neste perfil."""
    marcadas = ((janela, _u.GetPropW(janela, MARCA)) for janela in janelas_do_perfil(perfil))
    return next(((janela, porta) for janela, porta in marcadas if porta), None)


def aberta(janela: int) -> bool:
    return bool(_u.IsWindow(janela))


def na_frente(janela: int) -> bool:
    return _u.GetForegroundWindow() == janela


def trazer(janela: int) -> None:
    if _u.IsIconic(janela):
        _u.ShowWindow(janela, 9)  # SW_RESTORE
    _u.SetForegroundWindow(janela)


def fechar(janela: int) -> None:
    _u.PostMessageW(janela, WM_CLOSE, 0, 0)


def avisar(texto: str, pergunta: bool = False) -> bool:
    """Quadro do Windows, na frente de tudo. Com `pergunta`, diz se a resposta foi sim."""
    icone_e_botoes = 0x24 if pergunta else 0x10
    return _u.MessageBoxW(None, texto, "KORA", icone_e_botoes | 0x10000 | 0x40000) == 6


def acompanhar(letra: str, ao_chamar, a_cada_segundo) -> None:
    """Atende Ctrl+Alt+`letra` em qualquer programa, ate `a_cada_segundo` devolver False."""
    # Se outro programa ja usa o atalho, a KORA segue sem ele.
    tem_atalho = _u.RegisterHotKey(None, 1, CTRL | ALT | SEM_REPETIR, ord(letra))
    relogio = _u.SetTimer(None, 0, 1000, None)
    mensagem = wintypes.MSG()
    try:
        while _u.GetMessageW(ctypes.byref(mensagem), None, 0, 0) > 0:
            if mensagem.message == WM_HOTKEY:
                ao_chamar()
            elif mensagem.message == WM_TIMER and mensagem.wParam == relogio:
                if not a_cada_segundo():
                    return
            else:
                # As do icone perto do relogio (ver bandeja.py).
                _u.DispatchMessageW(ctypes.byref(mensagem))
    finally:
        _u.KillTimer(None, relogio)
        if tem_atalho:
            _u.UnregisterHotKey(None, 1)


# --- Identidade na barra de tarefas ---


class _Chave(ctypes.Structure):
    _fields_ = [("familia", ctypes.c_byte * 16), ("numero", wintypes.DWORD)]


class _Valor(ctypes.Structure):
    _fields_ = [("tipo", ctypes.c_ushort), ("_", ctypes.c_ushort * 3), ("texto", ctypes.c_wchar_p), ("_f", ctypes.c_void_p)]


def _guid(texto: str):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(texto).bytes_le)


def identificar(janela: int, comando: str, icone: str) -> bool:
    """Separa a KORA do Edge na barra de tarefas. Fixada la, abre o aplicativo, e nao so a janela sem servidor."""
    ctypes.OleDLL("ole32").CoInitialize(None)
    pegar = ctypes.WinDLL("shell32").SHGetPropertyStoreForWindow
    pegar.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    loja = ctypes.c_void_p()
    if pegar(janela, _guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), ctypes.byref(loja)) or not loja:
        return False
    # As funcoes do IPropertyStore, pela posicao: 2 Release, 6 SetValue, 7 Commit.
    tabela = ctypes.cast(loja, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    por = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_Chave), ctypes.POINTER(_Valor))(tabela[6])
    gravar, soltar = (ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(tabela[n]) for n in (7, 2))
    familia = _guid("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3")
    try:
        # O nome do aplicativo (5) por ultimo: so ai o Windows le os outros.
        partes = ((2, comando), (3, icone), (4, "KORA"), (5, "KORA.Aplicativo"))
        falhou = any(
            por(loja, ctypes.byref(_Chave(familia, numero)), ctypes.byref(_Valor(31, texto=texto)))
            for numero, texto in partes
        )
        return not (falhou or gravar(loja))
    finally:
        soltar(loja)
