import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm

fontes_instaladas = {f.name for f in font_manager.fontManager.ttflist}
ordem_fontes = ["Latin Modern Roman", "CMU Serif", "Computer Modern Roman", "DejaVu Serif"]
FONTE_GRAFICO = next((f for f in ordem_fontes if f in fontes_instaladas), "DejaVu Serif")

VERDE_GCC = "#226865"
VERDE_GCC_ESCURO = "#15443E"
VERDE_GCC_MEDIO = "#309794"

VINHO_GCC = "#920049"
VINHO_GCC_ESCURO = "#650033"
VINHO_GCC_CLARO = "#D07D79"

CINZA_GCC = "#B8B8B8"
CINZA_GCC_ESCURO = "#7F7F7F"

CORES_GCC = {
    "predominio_M": VERDE_GCC,
    "equilibrio_aproximado": CINZA_GCC,
    "predominio_F": VINHO_GCC,
}

COR_BARRA = VERDE_GCC
COR_LINHA_ZERO = "#444444"

CMAP_GCC = LinearSegmentedColormap.from_list(
    "cmap_gcc",
    [
        VERDE_GCC_ESCURO,
        VERDE_GCC,
        VERDE_GCC_MEDIO,
        CINZA_GCC,
        VINHO_GCC_CLARO,
        VINHO_GCC,
        VINHO_GCC_ESCURO,
    ],
    N=256,
)

NORM_GCC = TwoSlopeNorm(vmin=-1, vcenter=0, vmax=1)

def aplicar_estilo_graficos(usar_tex=False):
    plt.rcParams.update({
        "text.usetex": usar_tex,
        "figure.dpi": 120,
        "savefig.dpi": 300,
        "figure.figsize": (7.2, 4.4),
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "font.family": "serif",
        "font.serif": [FONTE_GRAFICO],
        "mathtext.fontset": "cm",
        "font.size": 10,
        "axes.titlesize": 10,
        "axes.labelsize": 9.5,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "legend.fontsize": 8.5,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": False,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    })
