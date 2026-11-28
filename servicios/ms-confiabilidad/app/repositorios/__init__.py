"""Fábrica de repositorios: la ÚNICA que sabe si se usa memoria o SQL (semana 2)."""
from app.config import Configuracion
from app.repositorios.base import RepositorioEscenarios
from app.repositorios.memoria import RepositorioMemoria
from app.repositorios.sql import RepositorioSQL, crear_motor


def crear_repositorio(config: Configuracion) -> RepositorioEscenarios:
    """Elige el repositorio según CONFIABILIDAD_TIPO_REPOSITORIO; el resto del código no se entera."""
    if config.tipo_repositorio == "memoria":
        return RepositorioMemoria()
    return RepositorioSQL(crear_motor(config.url_bd))
