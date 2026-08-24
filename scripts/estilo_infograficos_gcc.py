# =============================================================================
# Paleta e helpers dos infograficos
# =============================================================================
# Reexporta a paleta semantica de genero de estilo_graficos_tcc.py sem alterar nenhuma
# constante e acrescenta a familia neutra (grafite e azuis).
#
#     verde / vinho / cinza  ->  direcao da composicao de genero inferido
#     grafite / azuis        ->  quantidade sem direcao e estrutura da pagina
#
# A familia neutra tambem esta definida nos notebooks 24 e 25.
# =============================================================================

from matplotlib.colors import LinearSegmentedColormap

from estilo_graficos_tcc import (  # noqa: F401  (reexportados de propósito)
    aplicar_estilo_graficos,
    FONTE_GRAFICO,
    VERDE_GCC,
    VERDE_GCC_ESCURO,
    VERDE_GCC_MEDIO,
    VINHO_GCC,
    VINHO_GCC_ESCURO,
    VINHO_GCC_CLARO,
    CINZA_GCC,
    CINZA_GCC_ESCURO,
    COR_LINHA_ZERO,
    CMAP_GCC,
    NORM_GCC,
    CORES_GCC,
)

# =============================================================================
# Família neutra (mesmos valores do notebook 25)
# =============================================================================

GRAFITE_NEUTRO = "#4F5B62"

AZUL_1 = "#D7E6F2"  # azul muito claro
AZUL_2 = "#9CBFD8"  # azul claro/intermediário
AZUL_3 = "#4F83A8"  # azul médio
AZUL_4 = "#1F4E79"  # azul escuro

CMAP_NEUTRO = LinearSegmentedColormap.from_list(
    "cmap_neutro", [AZUL_1, AZUL_2, AZUL_3, AZUL_4], N=256
)

# =============================================================================
# Papéis na página, para não haver cor solta no script
# =============================================================================

# Estrutura: nada aqui carrega significado de dado.
COR_TITULO = GRAFITE_NEUTRO
COR_TEXTO = "#333333"
COR_NOTA = GRAFITE_NEUTRO
COR_BORDA = CINZA_GCC
COR_FUNDO_CARTAO = AZUL_1

# Quantidades sem direção de gênero (cobertura, magnitude, contagem).
COR_NEUTRA_FORTE = AZUL_4
COR_NEUTRA_MEDIA = AZUL_3

# =============================================================================
# Escala de redução dentro do TCC
# =============================================================================

# A figura é gerada em A4 (595,44 x 841,68 bp) e entra no LaTeX com
# height=0.88\textheight, ou seja, 623 bp de altura útil. keepaspectratio
# escolhe o menor fator entre largura e altura:
#     largura: 455 / 595,44 = 0,764
#     altura:  623 / 841,68 = 0,740  <- este
# Todo tamanho de fonte definido aqui é multiplicado por 0,740 na página
# impressa. Por isso os corpos pequenos partem de 8,5 pt: abaixo disso o texto
# sai com menos de 6 pt no PDF do trabalho.
FATOR_REDUCAO_TCC = 0.740

def pt_impresso(tamanho_figura):
    """Tamanho, em pontos, com que a fonte sai na página do TCC."""
    return tamanho_figura * FATOR_REDUCAO_TCC
