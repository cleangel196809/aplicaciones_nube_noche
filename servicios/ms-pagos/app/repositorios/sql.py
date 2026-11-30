"""Repositorio SQL con SQLModel (Parcial 2): los datos sobreviven al reinicio.

Tres tablas propias de ms-pagos (una base por servicio; nadie más las lee):

- ``autorizaciones``: el estado actual de cada pago.
- ``eventos_autorizacion``: historial de auditoría (solo se agregan filas).
- ``claves_idempotencia``: la clave de cada POST y la autorización que produjo.
  Al vivir en la base, reiniciar el servicio no permite cobrar dos veces.

SQLModel es síncrono; cada operación corre en un hilo aparte
(``asyncio.to_thread``) para no bloquear el bucle de eventos de FastAPI.
"""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlmodel import Field, Session, SQLModel, create_engine, func, select

from app.dominio import Autorizacion, EstadoAutorizacion, Evento

# --- Tablas -------------------------------------------------------------------


class AutorizacionTabla(SQLModel, table=True):
    __tablename__ = "autorizaciones"

    autorizacion_id: str = Field(primary_key=True, max_length=36)
    sku: str = Field(index=True, max_length=20)
    unidades: int
    total: str  # Decimal guardado como texto: exacto en cualquier motor
    medio_pago: str = Field(max_length=20)
    reserva_id: str | None = Field(default=None, max_length=64)
    estado: str = Field(index=True, max_length=20)
    creada_en: datetime = Field(index=True)
    actualizada_en: datetime


class EventoTabla(SQLModel, table=True):
    __tablename__ = "eventos_autorizacion"

    id: int | None = Field(default=None, primary_key=True)
    autorizacion_id: str = Field(
        index=True, foreign_key="autorizaciones.autorizacion_id", max_length=36
    )
    estado: str = Field(max_length=20)
    sub: str = Field(max_length=255)
    fecha: datetime


class ClaveIdempotenciaTabla(SQLModel, table=True):
    __tablename__ = "claves_idempotencia"

    clave: str = Field(primary_key=True, max_length=255)
    autorizacion_id: str = Field(max_length=36)
    creada_en: datetime


# --- Motor --------------------------------------------------------------------


def crear_motor(url: str) -> Engine:
    """Un motor por proceso. Con SQLite crea la carpeta del archivo si no existe."""
    es_sqlite = url.startswith("sqlite")
    opciones: dict = {}
    if es_sqlite:
        opciones["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            opciones["poolclass"] = StaticPool  # una sola conexión en memoria (pruebas)
        else:
            ruta = url.removeprefix("sqlite:///")
            Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    motor = create_engine(url, **opciones)
    if es_sqlite:

        @event.listens_for(motor, "connect")
        def _pragmas(conexion, _):  # pragma: no cover - se ejecuta al conectar
            cursor = conexion.cursor()
            cursor.execute("PRAGMA busy_timeout=5000")  # espera en vez de fallar si hay bloqueo
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    SQLModel.metadata.create_all(motor)
    return motor


def _utc(fecha: datetime) -> datetime:
    """SQLite no guarda la zona horaria: se restituye como UTC al leer."""
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=UTC)


def _a_dominio(fila: AutorizacionTabla) -> Autorizacion:
    return Autorizacion(
        autorizacion_id=fila.autorizacion_id,
        sku=fila.sku,
        unidades=fila.unidades,
        total=Decimal(fila.total),
        medio_pago=fila.medio_pago,
        reserva_id=fila.reserva_id,
        estado=EstadoAutorizacion(fila.estado),
        creada_en=_utc(fila.creada_en),
        actualizada_en=_utc(fila.actualizada_en),
    )


# --- Repositorios -------------------------------------------------------------


class RepositorioAutorizacionesSQL:
    def __init__(self, motor: Engine) -> None:
        self._motor = motor

    async def guardar(self, autorizacion: Autorizacion) -> None:
        await asyncio.to_thread(self._guardar, autorizacion)

    def _guardar(self, a: Autorizacion) -> None:
        with Session(self._motor) as s:
            fila = s.get(AutorizacionTabla, a.autorizacion_id) or AutorizacionTabla(
                autorizacion_id=a.autorizacion_id,
                sku=a.sku,
                unidades=a.unidades,
                total=str(a.total),
                medio_pago=a.medio_pago,
                reserva_id=a.reserva_id,
                estado=a.estado.value,
                creada_en=a.creada_en,
                actualizada_en=a.actualizada_en,
            )
            fila.estado = a.estado.value
            fila.actualizada_en = a.actualizada_en
            s.add(fila)
            s.commit()

    async def obtener(self, autorizacion_id: str) -> Autorizacion | None:
        return await asyncio.to_thread(self._obtener, autorizacion_id)

    def _obtener(self, autorizacion_id: str) -> Autorizacion | None:
        with Session(self._motor) as s:
            fila = s.get(AutorizacionTabla, autorizacion_id)
            return _a_dominio(fila) if fila else None

    async def listar(
        self,
        estado: EstadoAutorizacion | None,
        sku: str | None,
        limite: int,
        desplazamiento: int,
    ) -> tuple[list[Autorizacion], int]:
        return await asyncio.to_thread(self._listar, estado, sku, limite, desplazamiento)

    def _listar(self, estado, sku, limite, desplazamiento):
        with Session(self._motor) as s:
            consulta = select(AutorizacionTabla)
            if estado is not None:
                consulta = consulta.where(AutorizacionTabla.estado == estado.value)
            if sku is not None:
                consulta = consulta.where(AutorizacionTabla.sku == sku)
            total = s.exec(select(func.count()).select_from(consulta.subquery())).one()
            filas = s.exec(
                consulta.order_by(AutorizacionTabla.creada_en.desc())
                .offset(desplazamiento)
                .limit(limite)
            ).all()
            return [_a_dominio(f) for f in filas], total

    async def agregar_evento(self, evento: Evento) -> None:
        await asyncio.to_thread(self._agregar_evento, evento)

    def _agregar_evento(self, e: Evento) -> None:
        with Session(self._motor) as s:
            s.add(
                EventoTabla(
                    autorizacion_id=e.autorizacion_id,
                    estado=e.estado.value,
                    sub=e.sub,
                    fecha=e.fecha,
                )
            )
            s.commit()

    async def eventos(self, autorizacion_id: str) -> list[Evento]:
        return await asyncio.to_thread(self._eventos, autorizacion_id)

    def _eventos(self, autorizacion_id: str) -> list[Evento]:
        with Session(self._motor) as s:
            filas = s.exec(
                select(EventoTabla)
                .where(EventoTabla.autorizacion_id == autorizacion_id)
                .order_by(EventoTabla.id)
            ).all()
            return [
                Evento(
                    autorizacion_id=f.autorizacion_id,
                    estado=EstadoAutorizacion(f.estado),
                    sub=f.sub,
                    fecha=_utc(f.fecha),
                )
                for f in filas
            ]

    async def verificar(self) -> None:
        await asyncio.to_thread(self._verificar)

    def _verificar(self) -> None:
        with Session(self._motor) as s:
            s.exec(text("SELECT 1"))


class AlmacenIdempotenciaSQL:
    """Claves en la base. El candado sigue siendo por proceso (``asyncio.Lock``);
    entre réplicas, la clave primaria impide registrar la misma clave dos veces."""

    def __init__(self, motor: Engine) -> None:
        self._motor = motor
        self._bloqueos: dict[str, asyncio.Lock] = {}

    async def buscar(self, clave: str) -> str | None:
        return await asyncio.to_thread(self._buscar, clave)

    def _buscar(self, clave: str) -> str | None:
        with Session(self._motor) as s:
            fila = s.get(ClaveIdempotenciaTabla, clave)
            return fila.autorizacion_id if fila else None

    async def registrar(self, clave: str, autorizacion_id: str) -> None:
        await asyncio.to_thread(self._registrar, clave, autorizacion_id)

    def _registrar(self, clave: str, autorizacion_id: str) -> None:
        with Session(self._motor) as s:
            s.add(
                ClaveIdempotenciaTabla(
                    clave=clave,
                    autorizacion_id=autorizacion_id,
                    creada_en=datetime.now(UTC),
                )
            )
            try:
                s.commit()
            except IntegrityError:
                s.rollback()  # otra réplica registró la clave primero: se conserva la suya

    def bloqueo(self, clave: str) -> asyncio.Lock:
        return self._bloqueos.setdefault(clave, asyncio.Lock())
