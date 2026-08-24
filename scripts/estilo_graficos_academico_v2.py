import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

def aplicar_estilo_graficos():
    plt.rcParams.update({
        "figure.dpi": 120,
        "savefig.dpi": 300,
        "font.size": 10,
        "axes.titlesize": 11,
        "axes.labelsize": 10,
        "xtick.labelsize": 9,
        "ytick.labelsize": 9,
        "legend.fontsize": 9,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": False,
        "figure.figsize": (8, 4.8),
    })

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
