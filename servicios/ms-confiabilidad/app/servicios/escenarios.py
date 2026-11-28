"""Casos de uso de los escenarios guardados (CRUD + cálculo).

Regla de oro de la capa de servicio: NO importa FastAPI. Recibe datos de Python,
usa el repositorio (Protocol) y las fórmulas puras del dominio, y devuelve diccionarios.
"""
# dataclasses.replace crea una copia de un dataclass cambiando solo los campos indicados
from dataclasses import replace

# perf_counter mide duraciones cortas con alta precisión (para el histograma)
from time import perf_counter

import structlog
from opentelemetry import trace

from app import metricas
from app.config import Configuracion
from app.dominio import calculos
from app.dominio.modelos import Escenario, ServicioEscenario
from app.errores import ValorFueraDeRango
from app.esquemas import EscenarioActualizar, EscenarioEntrada
from app.repositorios.base import RepositorioEscenarios

# Registrador JSON; el middleware de correlación ya le puso request_id y trace_id a cada línea
log = structlog.get_logger()


class ServicioEscenarios:
    """Crea, lee, cambia y borra escenarios, y calcula su disponibilidad."""

    def __init__(self, repo: RepositorioEscenarios, config: Configuracion, tracer: trace.Tracer | None = None) -> None:
        self._repo = repo
        self._config = config
        # El tracer se inyecta en las pruebas; en producción sale del proveedor global
        self._tracer = tracer or trace.get_tracer("mercadoandino.confiabilidad")

    # ---------- Lectura ----------

    def listar(self, limite: int, desplazamiento: int) -> tuple[list[dict], int]:
        # Regla de negocio: la página no puede superar el tope configurado
        if limite > self._config.pagina_tamano_maximo:
            raise ValorFueraDeRango("limite", limite, f"<= {self._config.pagina_tamano_maximo}")
        escenarios, total = self._repo.listar(limite, desplazamiento)
        return [self._vista(e, "consultar") for e in escenarios], total

    def obtener(self, escenario_id: int) -> dict:
        return self._vista(self._repo.obtener(escenario_id), "consultar")

    def verificar_base(self) -> int:
        """Toca la base de verdad (un conteo): lo usa /health/ready."""
        return self._repo.contar()

    # ---------- Escritura ----------

    def crear(self, datos: EscenarioEntrada, creado_por: str) -> dict:
        escenario = Escenario(
            nombre=datos.nombre,
            slo=datos.slo,
            servicios=self._servicios(datos),
            minutos_mes=datos.minutos_mes,
            creado_por=creado_por,  # sale del sub del token, NUNCA del cuerpo de la petición
        )
        guardado = self._repo.crear(escenario)
        metricas.escenarios_guardados.add(1)  # el medidor sube
        log.info("escenario_creado", escenario_id=guardado.id, creado_por=creado_por)
        return self._vista(guardado, "crear")

    def reemplazar(self, escenario_id: int, datos: EscenarioEntrada, actor: str) -> dict:
        nuevo = Escenario(
            nombre=datos.nombre,
            slo=datos.slo,
            servicios=self._servicios(datos),
            minutos_mes=datos.minutos_mes,
        )
        guardado = self._repo.reemplazar(escenario_id, nuevo)
        log.info("escenario_reemplazado", escenario_id=escenario_id, actor=actor)
        return self._vista(guardado, "reemplazar")

    def actualizar(self, escenario_id: int, cambios: EscenarioActualizar, actor: str) -> dict:
        actual = self._repo.obtener(escenario_id)
        servicios = list(actual.servicios)
        if cambios.replicas:
            nombres = {s.nombre for s in servicios}
            # Un nombre que no está en el escenario es un error del cliente (422), no un cambio silencioso
            for nombre in cambios.replicas:
                if nombre not in nombres:
                    raise ValorFueraDeRango("replicas", nombre, f"el nombre de un servicio de {sorted(nombres)}")
            servicios = [
                replace(s, replicas=cambios.replicas.get(s.nombre, s.replicas)) for s in servicios
            ]
        modificado = replace(
            actual,
            slo=cambios.slo if cambios.slo is not None else actual.slo,
            servicios=servicios,
        )
        guardado = self._repo.reemplazar(escenario_id, modificado)
        log.info("escenario_actualizado", escenario_id=escenario_id, actor=actor)
        return self._vista(guardado, "actualizar")

    def eliminar(self, escenario_id: int, actor: str) -> None:
        self._repo.eliminar(escenario_id)
        metricas.escenarios_guardados.add(-1)  # el medidor baja
        log.info("escenario_eliminado", escenario_id=escenario_id, actor=actor)

    # ---------- Ayudas privadas ----------

    @staticmethod
    def _servicios(datos: EscenarioEntrada) -> list[ServicioEscenario]:
        """Convierte los servicios del esquema HTTP a objetos del dominio."""
        return [ServicioEscenario(s.nombre, s.disponibilidad, s.replicas) for s in datos.servicios]

    def _vista(self, escenario: Escenario, operacion: str) -> dict:
        """Calcula el resultado y arma el diccionario de respuesta. Aquí vive el tramo manual."""
        minutos = escenario.minutos_mes or self._config.minutos_mes_defecto
        inicio = perf_counter()
        # Tramo manual de la traza: nombre fijo (baja cardinalidad); el detalle va en atributos
        with self._tracer.start_as_current_span("confiabilidad.calcular") as tramo:
            tramo.set_attribute("confiabilidad.operacion", operacion)
            tramo.set_attribute("confiabilidad.servicios", len(escenario.servicios))
            resultado = calculos.evaluar_escenario(
                [(s.disponibilidad, s.replicas) for s in escenario.servicios], escenario.slo, minutos
            )
            tramo.set_attribute("confiabilidad.cumple_slo", resultado["cumple_slo"])
        # Atributo FINITO (cuatro operaciones posibles): nada de ids ni nombres de escenario
        metricas.escenarios_calculados.add(1, {"operacion": operacion})
        metricas.duracion_calculo.record(perf_counter() - inicio, {"operacion": operacion})
        decimales = self._config.decimales_porcentaje
        return {
            "id": escenario.id,
            "nombre": escenario.nombre,
            "slo": escenario.slo,
            "servicios": [
                {
                    "nombre": s.nombre,
                    "disponibilidad": s.disponibilidad,
                    "replicas": s.replicas,
                    "disponibilidad_efectiva": efectiva,
                }
                for s, efectiva in zip(escenario.servicios, resultado["efectivas"], strict=True)
            ],
            "minutos_mes": minutos,
            "creado_por": escenario.creado_por,
            "creado_en": escenario.creado_en,
            "disponibilidad_total": resultado["disponibilidad_total"],
            "porcentaje": f"{resultado['disponibilidad_total'] * 100:.{decimales}f} %",
            "indisponibilidad_minutos_mes": resultado["indisponibilidad_minutos_mes"],
            "presupuesto_minutos": resultado["presupuesto_minutos"],
            "cumple_slo": resultado["cumple_slo"],
        }
