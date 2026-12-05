"""Repositorio en memoria: se usa en las pruebas (CONFIABILIDAD_TIPO_REPOSITORIO=memoria)."""

# copy para devolver copias y que nadie modifique el diccionario interno sin querer
from copy import deepcopy

from app.dominio.modelos import Escenario
from app.errores import EscenarioDuplicado, EscenarioNoEncontrado


class RepositorioMemoria:
    """Guarda los escenarios en un diccionario {id: Escenario}. Se pierde al reiniciar."""

    def __init__(self) -> None:
        self._datos: dict[int, Escenario] = {}
        self._siguiente_id = 1

    def listar(self, limite: int, desplazamiento: int) -> tuple[list[Escenario], int]:
        # Se ordena por id para que la paginación sea estable
        todos = [self._datos[i] for i in sorted(self._datos)]
        return deepcopy(todos[desplazamiento : desplazamiento + limite]), len(todos)

    def obtener(self, escenario_id: int) -> Escenario:
        if escenario_id not in self._datos:
            raise EscenarioNoEncontrado(escenario_id)
        return deepcopy(self._datos[escenario_id])

    def crear(self, escenario: Escenario) -> Escenario:
        self._validar_nombre_libre(escenario.nombre, ignorar_id=None)
        escenario.id = self._siguiente_id
        self._siguiente_id += 1
        self._datos[escenario.id] = deepcopy(escenario)
        return deepcopy(escenario)

    def reemplazar(self, escenario_id: int, escenario: Escenario) -> Escenario:
        if escenario_id not in self._datos:
            raise EscenarioNoEncontrado(escenario_id)
        self._validar_nombre_libre(escenario.nombre, ignorar_id=escenario_id)
        # Se conservan el id, quién lo creó y cuándo: un PUT no cambia la "autoría" original
        original = self._datos[escenario_id]
        escenario.id = escenario_id
        escenario.creado_por = original.creado_por
        escenario.creado_en = original.creado_en
        self._datos[escenario_id] = deepcopy(escenario)
        return deepcopy(escenario)

    def eliminar(self, escenario_id: int) -> None:
        if escenario_id not in self._datos:
            raise EscenarioNoEncontrado(escenario_id)
        del self._datos[escenario_id]

    def contar(self) -> int:
        return len(self._datos)

    def _validar_nombre_libre(self, nombre: str, ignorar_id: int | None) -> None:
        """Lanza EscenarioDuplicado si otro escenario (distinto del ignorado) ya usa el nombre."""
        for otro in self._datos.values():
            if otro.nombre == nombre and otro.id != ignorar_id:
                raise EscenarioDuplicado(nombre)
