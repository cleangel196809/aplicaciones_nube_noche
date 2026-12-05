"""Contrato HTTP: qué JSON entra y qué JSON sale de cada endpoint."""

# Importa Annotated para adjuntar metadatos de validación a tipos de datos
# Importa Literal para restringir valores a opciones de texto específicas
# datetime para el campo creado_en de los escenarios
from datetime import datetime
from typing import Annotated, Any, Literal

# Importa BaseModel para definir esquemas JSON y Field para reglas de validación
from pydantic import BaseModel, Field, Strict, model_validator

# ==============================================================================
# TIPOS REUTILIZABLES (Custom Types con Annotated)
# ==============================================================================

# Representa un número decimal entre 0 y 1 (excluye 0, incluye 1)
# gt=0: greater than 0 (mayor que 0)
# le=1: less than or equal to 1 (menor o igual a 1)
# Parcial 3: Strict() = sin conversiones "amables". Antes `true` llegaba como 1 y `false` como 0
# (Pydantic convierte booleanos a número): Schemathesis lo detectó como "dato inválido aceptado".
# Strict sigue aceptando enteros en un float (1 es un número válido), pero ya no booleanos ni textos.
Fraccion = Annotated[float, Field(gt=0, le=1), Strict()]

# Entero estricto: rechaza true/false, "3" y 3.5
Entero = Annotated[int, Strict()]

# Representa opcionalmente un número entero mayor o igual a 1
# default=None: si no se envía en el JSON, su valor inicial es None
# ge=1: greater than or equal to 1 (mayor o igual a 1)
# le=44_640: un mes tiene como máximo 31 días (Parcial 3: sin tope, un entero gigante rompía el cálculo con 500)
MinutosMes = Annotated[Entero | None, Field(default=None, ge=1, le=44_640)]


# ==============================================================================
# 1. ESQUEMAS DE DISPONIBILIDAD
# ==============================================================================


class ServicioEnCadena(BaseModel):
    """Estructura individual de un servicio dentro de una cadena en serie."""

    # El nombre debe ser una cadena de texto no vacía (mínimo 1 carácter)
    nombre: str = Field(min_length=1, max_length=120)

    # Disponibilidad del servicio individual (debe ser un valor de tipo Fraccion)
    disponibilidad: Fraccion


class SerieEntrada(BaseModel):
    """JSON de entrada para calcular la disponibilidad en serie."""

    # Lista con al menos un servicio en cadena (min_length=1 evita listas vacías)
    servicios: list[ServicioEnCadena] = Field(min_length=1, max_length=100)

    # Minutos del mes opcionales para calcular el tiempo de caída
    minutos_mes: MinutosMes


class ParaleloEntrada(BaseModel):
    """JSON de entrada para calcular la disponibilidad con réplicas en paralelo."""

    # Disponibilidad de una sola réplica (entre 0 y 1)
    disponibilidad: Fraccion

    # Número de réplicas en paralelo (mínimo 1; máximo 100, igual que en los escenarios)
    replicas: Entero = Field(ge=1, le=100)

    # Minutos del mes opcionales para calcular el tiempo de caída
    minutos_mes: MinutosMes


class DisponibilidadSalida(BaseModel):
    """JSON de respuesta devuelto para cálculos de disponibilidad (serie/paralelo)."""

    # Resultado numérico puro (ej: 0.999)
    disponibilidad_total: float

    # Resultado formateado como texto porcentual (ej: "99.9%")
    porcentaje: str

    # Total de minutos estimados de inactividad al mes
    indisponibilidad_minutos_mes: float

    # Texto descriptivo con la fórmula matemática aplicada
    formula: str


class MttrSalida(BaseModel):
    """JSON de respuesta devuelto tras calcular disponibilidad con MTBF y MTTR."""

    # Disponibilidad calculada en decimal
    disponibilidad: float

    # Porcentaje formateado en texto
    porcentaje: str

    # Minutos de caída calculados al mes
    indisponibilidad_minutos_mes: float

    # Expresión o explicación de la fórmula utilizada
    formula: str


# ==============================================================================
# 2. ESQUEMAS DE MTBF (Tiempo Medio Entre Fallas)
# ==============================================================================


class MtbfEntrada(BaseModel):
    """JSON de entrada para calcular el MTBF de un sistema en serie."""

    # Tiempo medio entre fallas individual (estrictamente mayor a 0 horas)
    mtbf_individual_horas: Annotated[float, Strict()] = Field(gt=0, le=1_000_000_000)

    # Cantidad de servicios conectados (mínimo 1)
    servicios: Entero = Field(ge=1, le=1000)


class MtbfSalida(BaseModel):
    """JSON de respuesta para cálculos de MTBF."""

    # Tiempo medio entre fallas resultante para todo el sistema (en horas)
    mtbf_sistema_horas: float

    # Equivalente en días del MTBF calculado
    equivale_dias: float

    # Texto descriptivo de la fórmula aplicada
    formula: str


# ==============================================================================
# 3. ESQUEMAS DE PRESUPUESTO DE ERROR (Error Budget)
# ==============================================================================


class PresupuestoEntrada(BaseModel):
    """JSON de entrada para calcular el margen de error permitido."""

    # Objetivo de Nivel de Servicio (ej: 0.999)
    slo: Fraccion

    # Minutos totales del mes
    minutos_mes: MinutosMes


class PresupuestoSalida(BaseModel):
    """JSON de respuesta con el presupuesto de error calculado."""

    # Fracción decimal permitida de falla (1 - SLO)
    presupuesto_fraccion: float

    # Total de minutos al mes que el sistema puede estar fuera de servicio
    presupuesto_minutos: float

    # Representación en texto de la fórmula usada
    formula: str


# ==============================================================================
# 4. ESQUEMAS DE LATENCIA Y RENDIMIENTO
# ==============================================================================


class ColaLargaEntrada(BaseModel):
    """JSON de entrada para evaluar el impacto de la latencia en la cola larga."""

    # Cantidad de llamadas o peticiones independientes (mínimo 1)
    llamadas: Entero = Field(ge=1, le=10_000)

    # Probabilidad individual de respuesta rápida (por defecto 0.99, entre 0 y 1 excluyentes)
    percentil: Annotated[float, Strict()] = Field(default=0.99, gt=0, lt=1)


class ColaLargaSalida(BaseModel):
    """JSON de respuesta para análisis de cola larga."""

    # Probabilidad de que ninguna llamada sea lenta
    probabilidad_evitar_cola: float

    # Frecuencia promedio (1 de cada X peticiones sufrirá lentitud)
    una_de_cada: float

    # Texto explicativo de la fórmula matemática usada
    formula: str


class CompuestaEntrada(BaseModel):
    """JSON de entrada para calcular latencia acumulada según la estrategia."""

    # Lista con al menos una latencia en milisegundos (cada valor debe ser >= 0)
    # Tope de 1 hora por latencia y 1000 latencias: evita que la suma se desborde a infinito (500)
    latencias_ms: list[Annotated[float, Field(ge=0, le=3_600_000), Strict()]] = Field(min_length=1, max_length=1000)

    # Solo admite las cadenas exactas "secuencial" o "concurrente"
    estrategia: Literal["secuencial", "concurrente"]


class CompuestaSalida(BaseModel):
    """JSON de respuesta con el tiempo de latencia total calculado."""

    # Latencia total resultante en milisegundos
    total_ms: float

    # Explicación de la fórmula empleada según la estrategia
    formula: str


# ==============================================================================
# 5. ESQUEMAS DE ESCENARIOS (Parcial 2: CRUD con persistencia)
# ==============================================================================


class ServicioEscenarioEntrada(BaseModel):
    """Un servicio dentro de un escenario: su disponibilidad y cuántas réplicas tiene."""

    # Nombre del servicio (ej: "pagos"); sirve de llave para el PATCH de réplicas
    nombre: str = Field(min_length=1, max_length=120)

    # Disponibilidad de UNA réplica (entre 0 y 1)
    disponibilidad: Fraccion

    # Réplicas en paralelo; 1 significa "sin redundancia" (le=100 evita 10^9 réplicas por error)
    replicas: Entero = Field(default=1, ge=1, le=100)


class EscenarioEntrada(BaseModel):
    """JSON de entrada para crear (POST) o reemplazar (PUT) un escenario."""

    # Nombre único del escenario (si se repite, 409)
    nombre: str = Field(min_length=1, max_length=120)

    # Objetivo de nivel de servicio contra el que se compara el resultado
    slo: Fraccion

    # La cadena de servicios (todos deben funcionar a la vez): al menos uno
    servicios: list[ServicioEscenarioEntrada] = Field(min_length=1, max_length=100)

    # Minutos del mes; si no viene se usa minutos_mes_defecto de la configuración
    minutos_mes: MinutosMes

    @model_validator(mode="after")
    def nombres_de_servicio_unicos(self) -> "EscenarioEntrada":
        """Dos servicios con el mismo nombre harían ambiguo el PATCH de réplicas."""
        nombres = [s.nombre for s in self.servicios]
        if len(nombres) != len(set(nombres)):
            raise ValueError("Los nombres de los servicios del escenario no pueden repetirse")
        return self


class EscenarioActualizar(BaseModel):
    """PATCH: cambia solo el slo y/o las réplicas de algunos servicios (debe venir al menos uno)."""

    # Nuevo objetivo de servicio (opcional)
    slo: Fraccion | None = None

    # Réplicas nuevas por nombre de servicio, ej: {"pagos": 2}
    replicas: dict[str, Annotated[Entero, Field(ge=1, le=100)]] | None = None

    @model_validator(mode="after")
    def al_menos_un_campo(self) -> "EscenarioActualizar":
        """Un PATCH vacío no cambia nada: se rechaza con 422 para no devolver un 200 engañoso."""
        if not self.model_fields_set:
            raise ValueError("Envie slo o replicas para actualizar")
        return self


class ServicioEscenarioSalida(BaseModel):
    """Un servicio del escenario, con su disponibilidad efectiva ya calculada."""

    nombre: str
    disponibilidad: float
    replicas: int

    # A efectiva = 1 - (1 - A)^replicas
    disponibilidad_efectiva: float


class EscenarioSalida(BaseModel):
    """JSON de respuesta: el escenario guardado MÁS su resultado calculado."""

    id: int
    nombre: str
    slo: float
    servicios: list[ServicioEscenarioSalida]

    # Los minutos del mes que realmente se usaron en el cálculo
    minutos_mes: int

    # Sub del token de quien lo creó (nunca un campo del cuerpo)
    creado_por: str
    creado_en: datetime

    # ----- Resultado calculado -----
    disponibilidad_total: float
    porcentaje: str
    indisponibilidad_minutos_mes: float
    presupuesto_minutos: float
    cumple_slo: bool


# ==============================================================================
# 6. RESPUESTAS DE ERROR (Parcial 3)
#    Se documentan en el openapi.json para que el contrato diga TODO lo que la API puede
#    responder. Schemathesis compara cada respuesta real con esto.
# ==============================================================================


class ErrorSalida(BaseModel):
    """Forma única de los errores (CONVENCIONES.md §6): siempre trae `detail`."""

    detail: str


class ErrorValidacion(BaseModel):
    """422: lo rechaza Pydantic (detail = lista de errores) o una regla del dominio (campo, valor, regla)."""

    detail: str | list[dict[str, Any]]
    campo: str | None = None
    valor: Any = None
    regla: str | None = None


class SaludSalida(BaseModel):
    """Respuesta de las sondas: "activo", "lista" o "no_lista"."""

    estado: str


def respuesta_documentada(modelo: type[BaseModel], descripcion: str) -> dict[str, Any]:
    return {"model": modelo, "description": descripcion}


RESPUESTAS_SEGURIDAD: dict[int | str, dict[str, Any]] = {
    401: respuesta_documentada(ErrorSalida, "Falta el token o no es valido (trae WWW-Authenticate)"),
    403: respuesta_documentada(ErrorSalida, "El token es valido pero no tiene el ambito requerido"),
}
RESPUESTA_422: dict[int | str, dict[str, Any]] = {
    # 400: el cuerpo ni siquiera se pudo leer (bytes que no son JSON/UTF-8); 422: se leyó pero no cumple
    400: respuesta_documentada(ErrorSalida, "El cuerpo no se pudo leer (no es JSON valido)"),
    422: respuesta_documentada(ErrorValidacion, "Datos fuera de rango"),
}
RESPUESTA_404: dict[int | str, dict[str, Any]] = {404: respuesta_documentada(ErrorSalida, "No existe el escenario")}
RESPUESTA_409: dict[int | str, dict[str, Any]] = {
    409: respuesta_documentada(ErrorSalida, "Ya existe un escenario con ese nombre")
}
RESPUESTA_503: dict[int | str, dict[str, Any]] = {
    503: respuesta_documentada(ErrorSalida, "Mamparo lleno o base no disponible (trae Retry-After)")
}
