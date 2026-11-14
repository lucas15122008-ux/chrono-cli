"""O logo do ultron: a esfera do holograma do Ultron, em 16 x 16 pixels.

Cada letra do terminal mostra dois pixels, um em cima do outro ("▀" com a cor de cima na letra e a
de baixo no fundo), então o logo ocupa 16 colunas e 8 linhas. Os números são os tons do holograma,
do azul mais escuro (1) ao branco do núcleo (9); no ponto aparece o fundo do terminal. A versão
grande, para usar como ícone, é a terminal/ultron-icone.png.
"""
from rich.style import Style
from rich.text import Text

from cores import BRILHO, CIANO, PROFUNDO

TONS = {"1": "#0B3A55", "2": "#0F5A7A", "3": PROFUNDO, "4": CIANO, "5": "#3FBFDF",
        "6": BRILHO, "7": "#8BE0EE", "8": "#BCE9ED", "9": "#EAFBFC"}

DESENHO = (
    "......1221......",
    "....35422453....",
    "..15422224434...",
    "..54...1511213..",
    ".423...4.333122.",
    ".5.3..354342134.",
    "23.324655452..41",
    "32.323688542.321",
    "333.245886323.11",
    "24..254556423.11",
    ".431243453..3.2.",
    ".321333.4...311.",
    "..4121151...32..",
    "...3344222232...",
    "....24311231....",
    ".......11.......",
)

LARGURA = len(DESENHO[0])


def linhas():
    """As 8 linhas do logo, cada uma um Text da rich."""
    saida = []
    for cima, baixo in zip(DESENHO[::2], DESENHO[1::2]):
        linha = Text(no_wrap=True)
        for a, b in zip(cima, baixo):
            a, b = TONS.get(a), TONS.get(b)
            if a and b:
                linha.append("▀", Style(color=a, bgcolor=b))
            elif a:
                linha.append("▀", Style(color=a))
            elif b:
                linha.append("▄", Style(color=b))
            else:
                linha.append(" ")
        saida.append(linha)
    return saida
