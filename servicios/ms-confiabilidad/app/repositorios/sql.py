"""Repositorio SQL con SQLModel (semana 2).

- Local y pruebas: SQLite (un archivo o la memoria).
- Kubernetes (Parcial 3): PostgreSQL propio del servicio. Las 3 réplicas NO guardan nada en su
  disco: todas leen y escriben la misma base, por eso cualquier réplica puede morir sin perder datos.
"""

# contextmanager arma el "traductor" de errores de la base; Iterator lo tipa
from collections.abc import Iterator
from contextlib import contextmanager

# datetime para la columna creado_en
from datetime import UTC, datetime

# Path para crear la carpeta ./data si la base es un archivo SQLite
from pathlib import Path

# Lock: dos hilos del mismo pod no crean la tabla al mismo tiempo
from threading import Lock
from typing import Any

# exc trae los errores de SQLAlchemy; text permite SQL literal (el candado de PostgreSQL)
from sqlalchemy import JSON, Column, event, text
from sqlalchemy import exc as sa_exc
from sqlalchemy.engine import Engine

# StaticPool: en SQLite en memoria todas las sesiones comparten la MISMA conexión (pruebas)
from sqlalchemy.pool import StaticPool
from sqlmodel import Field, Session, SQLModel, col, create_engine, func, select

from app.dominio.modelos import Escenario, ServicioEscenario
from app.errores import BaseNoDisponible, EscenarioDuplicado, EscenarioNoEncontrado

# Número fijo del candado de PostgreSQL que ordena la creación de la tabla entre réplicas
CANDADO_ESQUEMA = 6005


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


def crear_motor(url: str, timeout_conexion: int = 2) -> Engine:
    """Un motor por proceso. NO toca la base: así el pod arranca aunque la base todavía no esté."""
    kw: dict[str, Any] = {}
    es_sqlite = url.startswith("sqlite")
    if es_sqlite:
        # FastAPI atiende en varios hilos; SQLite por defecto lo prohíbe, aquí lo permitimos
        kw["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kw["poolclass"] = StaticPool  # misma conexión en memoria (pruebas)
        elif url.startswith("sqlite:///"):
            # Si la base es un archivo, se crea su carpeta (ej: ./data) para que no falle al arrancar
            Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    else:
        # PostgreSQL: plazo corto para conectar y "ping" antes de reusar una conexión del pool
        # (si la base se reinició, la conexión vieja se descarta en vez de fallar la petición)
        kw["connect_args"] = {"connect_timeout": timeout_conexion}
        kw["pool_pre_ping"] = True
        kw["pool_size"] = 5
        kw["max_overflow"] = 5
        kw["pool_timeout"] = timeout_conexion
    motor = create_engine(url, **kw)
    if es_sqlite:

        @event.listens_for(motor, "connect")
        def _pragmas(conexion, _registro):  # pragma: no cover - se ejecuta al conectar
            cursor = conexion.cursor()
            cursor.execute("PRAGMA busy_timeout=5000")  # espera hasta 5 s si hay un bloqueo, en vez de fallar
            cursor.close()

    return motor


def crear_tablas(motor: Engine) -> None:
    """Crea la tabla si no existe (en un proyecto grande esto lo haría una migración con Alembic).

    Las 3 réplicas arrancan casi a la vez: en PostgreSQL un candado de transacción hace que
    solo una cree la tabla y las otras, al obtener el candado, ya la encuentren creada.
    """
    if motor.dialect.name == "postgresql":
        with motor.begin() as conexion:
            conexion.execute(text("SELECT pg_advisory_xact_lock(:clave)"), {"clave": CANDADO_ESQUEMA})
            SQLModel.metadata.create_all(conexion)
    else:
        SQLModel.metadata.create_all(motor)


@contextmanager
def _base_disponible() -> Iterator[None]:
    """Traduce "no hay conexión con la base" a un error del dominio (la API responde 503, no 500)."""
    try:
        yield
    except (sa_exc.OperationalError, sa_exc.InterfaceError, sa_exc.TimeoutError) as exc:
        raise BaseNoDisponible(type(exc).__name__) from exc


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
        {"nombre": s.nombre, "disponibilidad": s.disponibilidad, "replicas": s.replicas} for s in escenario.servicios
    ]


class RepositorioSQL:
    """Implementa RepositorioEscenarios (Protocol) sobre una base SQL."""

    def __init__(self, motor: Engine) -> None:
        self._motor = motor
        # La tabla se crea en el PRIMER uso, no al importar: si la base aún no está, el pod igual arranca
        self._esquema_listo = False
        self._candado = Lock()

    def _asegurar_esquema(self) -> None:
        if self._esquema_listo:
            return
        with self._candado:
            if not self._esquema_listo:
                crear_tablas(self._motor)
                self._esquema_listo = True

    def listar(self, limite: int, desplazamiento: int) -> tuple[list[Escenario], int]:
        with _base_disponible():
            self._asegurar_esquema()
            with Session(self._motor) as sesion:
                total = sesion.exec(select(func.count()).select_from(EscenarioTabla)).one()
                filas = sesion.exec(
                    select(EscenarioTabla).order_by(col(EscenarioTabla.id)).offset(desplazamiento).limit(limite)
                ).all()
                return [_a_dominio(f) for f in filas], total

    def obtener(self, escenario_id: int) -> Escenario:
        with _base_disponible():
            self._asegurar_esquema()
            with Session(self._motor) as sesion:
                fila = sesion.get(EscenarioTabla, escenario_id)
                if fila is None:
                    raise EscenarioNoEncontrado(escenario_id)
                return _a_dominio(fila)

    def crear(self, escenario: Escenario) -> Escenario:
        with _base_disponible():
            self._asegurar_esquema()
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
                except sa_exc.IntegrityError as exc:
                    # El nombre es único: la base rechazó el duplicado (también protege de dos réplicas a la vez)
                    sesion.rollback()
                    raise EscenarioDuplicado(escenario.nombre) from exc
                sesion.refresh(fila)
                return _a_dominio(fila)

    def reemplazar(self, escenario_id: int, escenario: Escenario) -> Escenario:
        with _base_disponible():
            self._asegurar_esquema()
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
                except sa_exc.IntegrityError as exc:
                    sesion.rollback()
                    raise EscenarioDuplicado(escenario.nombre) from exc
                sesion.refresh(fila)
                return _a_dominio(fila)

    def eliminar(self, escenario_id: int) -> None:
        with _base_disponible():
            self._asegurar_esquema()
            with Session(self._motor) as sesion:
                fila = sesion.get(EscenarioTabla, escenario_id)
                if fila is None:
                    raise EscenarioNoEncontrado(escenario_id)
                sesion.delete(fila)  # borrado FÍSICO: la fila desaparece de verdad
                sesion.commit()

    def contar(self) -> int:
        with _base_disponible():
            self._asegurar_esquema()
            with Session(self._motor) as sesion:
                return sesion.exec(select(func.count()).select_from(EscenarioTabla)).one()
