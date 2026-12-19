"""eta-clima-tools: extração, conversão e serviços climáticos para as projeções do
modelo Eta (CMIP5) publicadas no data.inpe.br.

Comando instalado pelo pip: eta-clima.

Como biblioteca:
    from eta_clima_tools import recortar, Area
    recortar("pr", "SAM-20", "BESM", "rcp45", "2071", "2080",
             Area.ponto(-46.6, -23.5), saida="saida/")
"""
__version__ = "0.1.0.dev0"

from .leitura import Area  # noqa: E402
from .recorte import recortar  # noqa: E402

__all__ = ["__version__", "Area", "recortar"]
