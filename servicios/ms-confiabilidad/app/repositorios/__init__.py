"""Fábrica de repositorios: la ÚNICA que sabe si se usa memoria o SQL (semana 2)."""

from app.config import Configuracion
from app.repositorios.base import RepositorioEscenarios
from app.repositorios.memoria import RepositorioMemoria
from app.repositorios.sql import RepositorioSQL, crear_motor


def crear_repositorio(config: Configuracion) -> RepositorioEscenarios:
    """Elige el repositorio según CONFIABILIDAD_TIPO_REPOSITORIO; el resto del código no se entera.

    Parcial 3: el repositorio SQL se envuelve en un circuito (la memoria no lo necesita: no se cae).
    """
    # Import local: resiliencia importa el Protocol de este paquete, así se evita un ciclo de imports
    from app.resiliencia import RepositorioConCircuito

    if config.tipo_repositorio == "memoria":
        return RepositorioMemoria()
    sql = RepositorioSQL(crear_motor(config.url_bd, config.bd_timeout_conexion))
    return RepositorioConCircuito(sql, config.breaker_fallos, config.breaker_reset_segundos)
