"""El contrato del repositorio (Protocol): lo único que la capa de servicio conoce.

Cualquier clase que tenga estos métodos sirve (memoria para las pruebas, SQL para dev y prod).
Cambiar de uno a otro es cambiar la fábrica, no el servicio (semana 2).
"""

# Protocol define una "interfaz estructural": no hace falta heredar, basta con tener los métodos
from typing import Protocol

from app.dominio.modelos import Escenario


class RepositorioEscenarios(Protocol):
    """Operaciones de persistencia de los escenarios."""

    def listar(self, limite: int, desplazamiento: int) -> tuple[list[Escenario], int]:
        """Devuelve (la página pedida, el total de escenarios) para el X-Total-Count."""
        ...

    def obtener(self, escenario_id: int) -> Escenario:
        """Devuelve el escenario o lanza EscenarioNoEncontrado."""
        ...

    def crear(self, escenario: Escenario) -> Escenario:
        """Guarda un escenario nuevo (lanza EscenarioDuplicado si el nombre ya existe)."""
        ...

    def reemplazar(self, escenario_id: int, escenario: Escenario) -> Escenario:
        """PUT: cambia todos los campos de uno existente (no crea si no existe)."""
        ...

    def eliminar(self, escenario_id: int) -> None:
        """DELETE físico: un escenario es un cálculo, no un hecho de negocio."""
        ...

    def contar(self) -> int:
        """Cuántos escenarios hay (también sirve para comprobar que la base responde)."""
        ...
