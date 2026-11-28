"""Repositorio SQL con SQLModel (semana 2): SQLite por defecto, cualquier base por url_bd."""
# datetime para la columna creado_en
from datetime import UTC, datetime

# Path para crear la carpeta ./data si la base es un archivo SQLite
from pathlib import Path

# event para configurar SQLite al conectar; JSON/Column para guardar la lista de servicios
from sqlalchemy import JSON, Column, event
from sqlalchemy.exc import IntegrityError

# StaticPool: en SQLite en memoria todas las sesiones comparten la MISMA conexión (pruebas)
from sqlalchemy.pool import StaticPool
from sqlmodel import Field, Session, SQLModel, create_engine, func, select

from app.dominio.modelos import Escenario, ServicioEscenario
from app.errores import EscenarioDuplicado, EscenarioNoEncontrado


class EscenarioTabla(SQLModel, table=True):
    """Fila de la tabla `escenarios`. Es un detalle de este archivo: el servicio nunca la ve."""

    __tablename__ = "escenarios"

    id: int | None = Field(default=None, primary_key=True)
    # unique=True: la base misma impide dos escenarios con el mismo nombre (409 en la API)
    nombre: str = Field(max_length=120, unique=True, index=True)
    slo: float
    # La lista de servicios se guarda como JSON dentro de la fila (es pequeña y siempre se lee entera)
    servicios: list = Field(sa_column=Column(JSON, nullable=False))
    minutos_mes: int | None = None
    creado_por: str = Field(default="desconocido", max_length=200)
    creado_en: datetime = Field(default_factory=lambda: datetime.now(UTC))


def crear_motor(url: str):
    """Un motor por proceso. SQLite: hilo compartido y espera ante bloqueos."""
    es_sqlite = url.startswith("sqlite")
    kw: dict = {}
    if es_sqlite:
        # FastAPI atiende en varios hilos; SQLite por defecto lo prohíbe, aquí lo permitimos
        kw["connect_args"] = {"check_same_thread": False}
        en_memoria = url in ("sqlite://", "sqlite:///:memory:")
        if en_memoria:
            kw["poolclass"] = StaticPool  # misma conexión en memoria (pruebas)
        elif url.startswith("sqlite:///"):
            # Si la base es un archivo, se crea su carpeta (ej: ./data) para que no falle al arrancar
            Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    motor = create_engine(url, **kw)
    if es_sqlite:

        @event.listens_for(motor, "connect")
        def _pragmas(conexion, _registro):  # pragma: no cover - se ejecuta al conectar
            cursor = conexion.cursor()
            cursor.execute("PRAGMA busy_timeout=5000")  # espera hasta 5 s si hay un bloqueo, en vez de fallar
            cursor.close()

    # Crea la tabla si no existe (en un proyecto grande esto lo haría una migración con Alembic)
    SQLModel.metadata.create_all(motor)
    return motor


def _a_dominio(fila: EscenarioTabla) -> Escenario:
    """Convierte la fila de la base en el objeto de dominio."""
    return Escenario(
        id=fila.id,
        nombre=fila.nombre,
        slo=fila.slo,
        servicios=[ServicioEscenario(**s) for s in fila.servicios],
        minutos_mes=fila.minutos_mes,
        creado_por=fila.creado_por,
        creado_en=fila.creado_en,
    )


def _servicios_a_json(escenario: Escenario) -> list[dict]:
    """Convierte la lista de ServicioEscenario a una lista de diccionarios para la columna JSON."""
    return [
        {"nombre": s.nombre, "disponibilidad": s.disponibilidad, "replicas": s.replicas}
        for s in escenario.servicios
    ]


class RepositorioSQL:
    """Implementa RepositorioEscenarios (Protocol) sobre una base SQL."""

    def __init__(self, motor) -> None:
        self._motor = motor

    def listar(self, limite: int, desplazamiento: int) -> tuple[list[Escenario], int]:
        with Session(self._motor) as sesion:
            total = sesion.exec(select(func.count()).select_from(EscenarioTabla)).one()
            filas = sesion.exec(
                select(EscenarioTabla).order_by(EscenarioTabla.id).offset(desplazamiento).limit(limite)
            ).all()
            return [_a_dominio(f) for f in filas], total

    def obtener(self, escenario_id: int) -> Escenario:
        with Session(self._motor) as sesion:
            fila = sesion.get(EscenarioTabla, escenario_id)
            if fila is None:
                raise EscenarioNoEncontrado(escenario_id)
            return _a_dominio(fila)

    def crear(self, escenario: Escenario) -> Escenario:
        with Session(self._motor) as sesion:
            fila = EscenarioTabla(
                nombre=escenario.nombre,
                slo=escenario.slo,
                servicios=_servicios_a_json(escenario),
                minutos_mes=escenario.minutos_mes,
                creado_por=escenario.creado_por,
                creado_en=escenario.creado_en,
            )
            sesion.add(fila)
            try:
                sesion.commit()
            except IntegrityError as exc:
                # El nombre es único: la base rechazó el duplicado (también protege de dos peticiones a la vez)
                sesion.rollback()
                raise EscenarioDuplicado(escenario.nombre) from exc
            sesion.refresh(fila)
            return _a_dominio(fila)

    def reemplazar(self, escenario_id: int, escenario: Escenario) -> Escenario:
        with Session(self._motor) as sesion:
            fila = sesion.get(EscenarioTabla, escenario_id)
            if fila is None:
                raise EscenarioNoEncontrado(escenario_id)
            # Se cambian los datos, pero NO el id, quién lo creó ni cuándo
            fila.nombre = escenario.nombre
            fila.slo = escenario.slo
            fila.servicios = _servicios_a_json(escenario)
            fila.minutos_mes = escenario.minutos_mes
            sesion.add(fila)
            try:
                sesion.commit()
            except IntegrityError as exc:
                sesion.rollback()
                raise EscenarioDuplicado(escenario.nombre) from exc
            sesion.refresh(fila)
            return _a_dominio(fila)

    def eliminar(self, escenario_id: int) -> None:
        with Session(self._motor) as sesion:
            fila = sesion.get(EscenarioTabla, escenario_id)
            if fila is None:
                raise EscenarioNoEncontrado(escenario_id)
            sesion.delete(fila)  # borrado FÍSICO: la fila desaparece de verdad
            sesion.commit()

    def contar(self) -> int:
        with Session(self._motor) as sesion:
            return sesion.exec(select(func.count()).select_from(EscenarioTabla)).one()
