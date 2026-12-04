"""Menu do ultron que se navega com as setas do teclado.

Não sabe nada de agentes: recebe os itens, mostra e devolve a escolha. Lê as teclas com o
terminal em modo "cbreak" (cada tecla chega na hora, sem eco) e sempre devolve o terminal como
estava, também com Ctrl+C.
"""
import codecs
import fcntl
import os
import select
import struct
import sys
import termios
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Optional, Tuple

from rich.live import Live
from rich.text import Text

from cores import BRILHO, DETALHE, ERRO


SETAS = {b"[A": "cima", b"OA": "cima", b"[B": "baixo", b"OB": "baixo"}


def _mais(fd, espera):
    """O próximo byte, se ele chegar em até `espera` segundos; senão b""."""
    pronto, _, _ = select.select([fd], [], [], espera)
    return os.read(fd, 1) if pronto else b""


def ler_tecla(fd, espera=0.05):
    """Uma tecla: "cima", "baixo", "enter", "esc", uma letra (minúscula) ou "" (desconhecida)."""
    byte = os.read(fd, 1)
    if byte in (b"\r", b"\n"):
        return "enter"
    if byte in (b"", b"\x04"):  # fim da entrada ou Ctrl+D
        return "esc"
    if byte != b"\x1b":
        try:
            letra = byte.decode("ascii")
        except UnicodeDecodeError:
            return ""
        return letra.lower() if letra.isprintable() else ""
    sequencia = _sequencia(fd, espera)
    return "esc" if sequencia is None else SETAS.get(sequencia, "")


def _sequencia(fd, espera):
    """Depois de um Esc: None se ele veio sozinho; senão o resto da sequência (b"[A" numa seta).

    A sequência de uma seta pode chegar em pedaços, por isso espera um pouco por cada byte.
    """
    sequencia = _mais(fd, espera)
    if not sequencia:
        return None
    if sequencia in (b"[", b"O"):
        while True:
            byte = _mais(fd, espera)
            sequencia += byte
            if not byte or 0x40 <= byte[0] <= 0x7E:  # o último byte de uma sequência
                break
    return sequencia


@dataclass
class Item:
    rotulo: str
    detalhe: str = ""
    marca: str = " "  # a coluna do ● (o item atual)
    valor: object = None
    erro: bool = False  # o detalhe é uma mensagem de erro


class Menu:
    def __init__(self, titulo, itens, posicao=0):
        self.titulo = titulo
        self.itens = list(itens)
        self.posicao = posicao

    def mover(self, passo):
        self.posicao = (self.posicao + passo) % len(self.itens)

    def item(self):
        return self.itens[self.posicao]

    def __rich_console__(self, console, options):
        nome, _, dica = self.titulo.partition("   ")
        yield Text.assemble((nome, BRILHO), ("   " + dica if dica else "", DETALHE),
                            no_wrap=True, overflow="ellipsis")
        yield from _linhas(self.itens, self.posicao, options.max_width)


def _linhas(itens, posicao, largura_da_tela, marcas=True):
    """Uma linha por item, montada à mão: numa tabela, um detalhe comprido (um erro) apertava as
    outras colunas até sumir com o ▸ e o ●."""
    largura = max(len(item.rotulo) for item in itens)
    # "▸ ● " antes (sem a coluna do ●, só "▸ ") e um espaço depois do nome.
    espaco = max(largura_da_tela - largura - (5 if marcas else 3), 0)
    for numero, item in enumerate(itens):
        escolhido = numero == posicao
        linha = Text(no_wrap=True, overflow="ellipsis")
        linha.append("▸ " if escolhido else "  ", style=BRILHO)
        if marcas:
            linha.append(item.marca + " ", style=BRILHO)
        linha.append(item.rotulo.ljust(largura), style=f"bold {BRILHO}" if escolhido else None)
        if item.detalhe and espaco:
            detalhe = Text(item.detalhe, style=ERRO if item.erro else DETALHE)
            detalhe.truncate(espaco, overflow="ellipsis")
            linha.append(" ")
            linha.append(detalhe)
        yield linha


@contextmanager
def teclado(limpar=True):
    """Terminal em modo "cbreak" (cada tecla na hora, sem eco); sempre volta como estava.

    Com limpar, o que foi digitado antes de o menu abrir é jogado fora.
    """
    fd = sys.stdin.fileno()
    antes = termios.tcgetattr(fd)
    novo = list(antes)
    novo[3] &= ~(termios.ICANON | termios.ECHO | termios.ECHOCTL)  # Ctrl+C continua valendo
    novo[6] = list(antes[6])
    novo[6][termios.VMIN], novo[6][termios.VTIME] = 1, 0
    try:
        if limpar:
            termios.tcflush(fd, termios.TCIFLUSH)  # o que foi digitado antes não conta
        termios.tcsetattr(fd, termios.TCSANOW, novo)
        yield fd
    finally:
        termios.tcsetattr(fd, termios.TCSANOW, antes)


def escolher(console, menu, teclas=(), alternar=None) -> Optional[Tuple[str, Item]]:
    """Mostra o menu até Enter (("enter", item)), uma das `teclas` ((tecla, item)) ou Esc (None).

    Com `alternar` (uma função que recebe o item), o Enter chama a função e o menu continua
    aberto, para ligar e desligar vários itens; se ela devolver True, o menu fecha.
    """
    try:
        with teclado() as fd, Live(menu, console=console, transient=True, auto_refresh=False) as ao_vivo:
            while True:
                tecla = ler_tecla(fd)
                if tecla in ("cima", "baixo"):
                    menu.mover(-1 if tecla == "cima" else 1)
                    ao_vivo.update(menu, refresh=True)
                elif tecla == "enter":
                    if alternar is None or alternar(menu.item()):
                        return "enter", menu.item()
                    ao_vivo.update(menu, refresh=True)
                elif tecla in teclas:
                    return tecla, menu.item()
                elif tecla == "esc":
                    return None
    except KeyboardInterrupt:
        return None


class _Campo:
    def __init__(self, rotulo, dica):
        self.rotulo, self.dica, self.texto = rotulo, dica, ""

    def __rich__(self):
        return Text.assemble((self.rotulo + " ", BRILHO), self.texto, ("▏", BRILHO),
                             ("   " + self.dica if self.dica else "", DETALHE), no_wrap=True, overflow="ellipsis")


def ler_texto(console, rotulo, dica="") -> Optional[str]:
    """Uma linha digitada; None com Esc, Ctrl+C ou Ctrl+D. Feito aqui, e não com o input(), porque
    no readline do Mac o Esc se junta à tecla seguinte (Esc e depois "vendas" virava "endas")."""
    campo = _Campo(rotulo, dica)
    decodificar = codecs.getincrementaldecoder("utf-8")(errors="ignore")
    try:
        with teclado() as fd, Live(campo, console=console, transient=True, auto_refresh=False) as ao_vivo:
            while True:
                byte = os.read(fd, 1)
                if byte in (b"\r", b"\n"):
                    return campo.texto.strip()
                if byte == b"" or (byte == b"\x04" and not campo.texto):
                    return None
                if byte in (b"\x7f", b"\x08"):  # apagar
                    campo.texto = campo.texto[:-1]
                elif byte == b"\x15":  # Ctrl+U apaga tudo
                    campo.texto = ""
                elif byte == b"\x1b":
                    if _sequencia(fd, 0.05) is None:
                        return None
                    continue  # setas e outras teclas especiais não fazem nada aqui
                else:
                    letra = decodificar.decode(byte)
                    if not (letra and letra.isprintable()):
                        continue  # metade de uma letra com acento, ou um caractere de controle
                    campo.texto += letra
                ao_vivo.update(campo, refresh=True)
    except KeyboardInterrupt:
        return None


# O menu da barra: o ultron lê a primeira tecla da linha antes do input(). Se não for a barra,
# ela volta para a entrada do terminal e o input() (o readline) a lê como se nada tivesse
# acontecido. No Mac, o readline é o libedit, que ignora o texto pronto do insert_text: por isso
# a tecla volta pelo próprio terminal (TIOCSTI).

FILA = 512  # o terminal do Mac descarta o que passa de 1024 bytes esperando na entrada
PEDACO = 256


def pendentes(fd, espera=0.02):
    """Os bytes que já chegaram ou chegam logo em seguida: numa colagem, tudo chega de uma vez."""
    dados = b""
    while select.select([fd], [], [], espera)[0]:
        bloco = os.read(fd, 4096)
        if not bloco:
            break
        dados += bloco
    return dados


def _na_fila(fd):
    return struct.unpack("i", fcntl.ioctl(fd, termios.FIONREAD, b"\0\0\0\0"))[0]


def _empurrar(fd, dados):
    for byte in dados:
        fcntl.ioctl(fd, termios.TIOCSTI, bytes([byte]))


def devolver(fd, dados):
    """Põe os bytes de volta na entrada do terminal, como se tivessem acabado de ser digitados.

    Chame com o eco desligado (dentro do teclado()): senão o terminal os mostra duas vezes. Uma
    colagem grande vai aos poucos, conforme o input() lê, para não passar do limite da fila.
    """
    _empurrar(fd, dados[:FILA])
    if len(dados) > FILA:
        threading.Thread(target=_devolver_aos_poucos, args=(fd, dados[FILA:]), daemon=True).start()


def _devolver_aos_poucos(fd, dados):
    try:
        for inicio in range(0, len(dados), PEDACO):
            limite = time.monotonic() + 5  # ninguém lendo por 5 s: desiste do resto
            while _na_fila(fd) > FILA - PEDACO:
                if time.monotonic() > limite:
                    return
                time.sleep(0.005)
            _empurrar(fd, dados[inicio:inicio + PEDACO])
    except OSError:
        pass


class MenuComFiltro:
    """A linha que se digita (o prompt e o texto) e, embaixo, só os itens que começam com o texto."""

    def __init__(self, prompt, itens, texto, dica=""):
        self.prompt = prompt  # um Text, com a cor do prompt
        self.todos = list(itens)
        self.texto = texto
        self.dica = dica
        self.posicao = 0

    def itens(self):
        procurado = self.texto.lower()
        return [item for item in self.todos if item.rotulo.lower().startswith(procurado)]

    def item(self):
        itens = self.itens()
        return itens[min(self.posicao, len(itens) - 1)] if itens else None

    def mover(self, passo):
        itens = self.itens()
        if itens:
            self.posicao = (min(self.posicao, len(itens) - 1) + passo) % len(itens)

    def __rich_console__(self, console, options):
        yield Text.assemble(self.prompt, self.texto, ("▏", BRILHO), no_wrap=True, overflow="ellipsis")
        itens = self.itens()
        if itens:
            yield from _linhas(itens, min(self.posicao, len(itens) - 1), options.max_width, marcas=False)
        else:
            yield Text(f"  nenhum comando começa com {self.texto}", style=DETALHE, no_wrap=True, overflow="ellipsis")
        if self.dica:
            yield Text(self.dica, style=DETALHE, no_wrap=True, overflow="ellipsis")


def filtrar(console, fd, menu):
    """Mostra o MenuComFiltro enquanto se digita. Chame dentro do teclado(). Devolve:

    ("enter", item) — Enter num item;
    ("digitar", texto) — o texto vai para a linha comum (um espaço depois de um comando, por exemplo);
    ("enviar", texto) — Enter sem nenhum item, o texto vai como foi digitado;
    None — Esc, ou apagou tudo.
    """
    decodificar = codecs.getincrementaldecoder("utf-8")(errors="ignore")
    with Live(menu, console=console, transient=True, auto_refresh=False) as ao_vivo:
        while True:
            byte = os.read(fd, 1)
            if byte in (b"\r", b"\n"):
                item = menu.item()
                return ("enter", item) if item else ("enviar", menu.texto)
            if byte in (b"", b"\x04", b"\x15"):  # fim da entrada, Ctrl+D ou Ctrl+U
                return None
            if byte in (b"\x7f", b"\x08"):  # apagar
                menu.texto = menu.texto[:-1]
                if not menu.texto:
                    return None
            elif byte == b"\t":  # completa com o item escolhido
                if menu.item():
                    menu.texto = menu.item().rotulo
            elif byte == b"\x1b":
                sequencia = _sequencia(fd, 0.05)
                if sequencia is None:
                    return None
                if SETAS.get(sequencia) in ("cima", "baixo"):
                    menu.mover(-1 if SETAS[sequencia] == "cima" else 1)
            else:
                letra = decodificar.decode(byte)
                if not (letra and letra.isprintable()):
                    continue
                menu.texto += letra
                menu.posicao = 0
                if " " in menu.texto and not menu.itens():
                    return "digitar", menu.texto  # "/modelo qwen": o resto se digita na linha comum
            ao_vivo.update(menu, refresh=True)
