import json
from datetime import datetime, timezone
from typing import Protocol

from sqlalchemy import event
from sqlalchemy.pool import StaticPool
from sqlmodel import Field, Session, SQLModel, create_engine, func, select

from app.errores import ConflictoEstadoPedido, PedidoNoEncontrado
from app.esquemas import ItemPedido, PedidoSalida


class PedidoFila(SQLModel, table=True):
    __tablename__ = "pedidos"
    id: str = Field(primary_key=True)
    cliente_id: str = Field(index=True)
    items_json: str
    total: float = 0.0
    estado: str = Field(default="CONFIRMADO", index=True)
    nota: str | None = Field(default=None, max_length=200)
    creado_por: str = "sistema"
    cancelado_por: str | None = None
    compensacion_pendiente: bool = False
    creado_en: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ClaveIdempotenciaFila(SQLModel, table=True):
    __tablename__ = "claves_idempotencia"
    clave: str = Field(primary_key=True)
    pedido_id: str = Field(index=True)


class RepositorioPedidos(Protocol):
    def buscar_por_clave(self, clave: str) -> str | None: ...
    def registrar_clave(self, clave: str, pedido_id: str) -> None: ...
    def crear(self, pedido: PedidoSalida) -> PedidoSalida: ...
    def obtener(self, pedido_id: str) -> PedidoSalida: ...
    def listar(self, estado: str | None, limite: int, desplazamiento: int) -> tuple[list[PedidoSalida], int]: ...
    def actualizar_nota(self, pedido_id: str, nota: str) -> PedidoSalida: ...
    def cambiar_estado(
        self,
        pedido_id: str,
        estado: str,
        *,
        cancelado_por: str | None = None,
        compensacion_pendiente: bool | None = None,
    ) -> PedidoSalida: ...
    def eliminar(self, pedido_id: str) -> None: ...


def crear_motor(url: str):
    es_sqlite = url.startswith("sqlite")
    kwargs: dict = {}
    if es_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kwargs["poolclass"] = StaticPool
    motor = create_engine(url, **kwargs)
    if es_sqlite:
        @event.listens_for(motor, "connect")
        def _pragmas(conexion, _):
            cur = conexion.cursor()
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()
    SQLModel.metadata.create_all(motor)
    return motor


def _a_salida(fila: PedidoFila) -> PedidoSalida:
    items = [ItemPedido.model_validate(x) for x in json.loads(fila.items_json)]
    return PedidoSalida(
        id=fila.id,
        cliente_id=fila.cliente_id,
        items=items,
        total=fila.total,
        estado=fila.estado,  # type: ignore[arg-type]
        nota=fila.nota,
        creado_por=fila.creado_por,
        cancelado_por=fila.cancelado_por,
        compensacion_pendiente=fila.compensacion_pendiente,
        creado_en=fila.creado_en,
    )


class RepositorioPedidosSQL:
    def __init__(self, motor) -> None:
        self._motor = motor

    def buscar_por_clave(self, clave: str) -> str | None:
        with Session(self._motor) as sesion:
            fila = sesion.get(ClaveIdempotenciaFila, clave)
            return fila.pedido_id if fila else None

    def registrar_clave(self, clave: str, pedido_id: str) -> None:
        with Session(self._motor) as sesion:
            if sesion.get(ClaveIdempotenciaFila, clave) is None:
                sesion.add(ClaveIdempotenciaFila(clave=clave, pedido_id=pedido_id))
                sesion.commit()

    def crear(self, pedido: PedidoSalida) -> PedidoSalida:
        with Session(self._motor) as sesion:
            fila = PedidoFila(
                id=pedido.id,
                cliente_id=pedido.cliente_id,
                items_json=json.dumps([i.model_dump() for i in pedido.items]),
                total=pedido.total,
                estado=pedido.estado,
                nota=pedido.nota,
                creado_por=pedido.creado_por,
                cancelado_por=pedido.cancelado_por,
                compensacion_pendiente=pedido.compensacion_pendiente,
                creado_en=pedido.creado_en,
            )
            sesion.add(fila)
            sesion.commit()
            sesion.refresh(fila)
            return _a_salida(fila)

    def obtener(self, pedido_id: str) -> PedidoSalida:
        with Session(self._motor) as sesion:
            fila = sesion.get(PedidoFila, pedido_id)
            if fila is None:
                raise PedidoNoEncontrado(pedido_id)
            return _a_salida(fila)

    def listar(self, estado: str | None, limite: int, desplazamiento: int) -> tuple[list[PedidoSalida], int]:
        with Session(self._motor) as sesion:
            consulta = select(PedidoFila)
            if estado:
                consulta = consulta.where(PedidoFila.estado == estado)
            total = sesion.exec(select(func.count()).select_from(consulta.subquery())).one()
            filas = sesion.exec(consulta.order_by(PedidoFila.creado_en.desc()).offset(desplazamiento).limit(limite)).all()
            return [_a_salida(f) for f in filas], total

    def actualizar_nota(self, pedido_id: str, nota: str) -> PedidoSalida:
        with Session(self._motor) as sesion:
            fila = sesion.get(PedidoFila, pedido_id)
            if fila is None:
                raise PedidoNoEncontrado(pedido_id)
            if fila.estado != "CONFIRMADO":
                raise ConflictoEstadoPedido("Solo se puede modificar la nota si el pedido esta CONFIRMADO")
            fila.nota = nota
            sesion.add(fila)
            sesion.commit()
            sesion.refresh(fila)
            return _a_salida(fila)

    def cambiar_estado(
        self,
        pedido_id: str,
        estado: str,
        *,
        cancelado_por: str | None = None,
        compensacion_pendiente: bool | None = None,
    ) -> PedidoSalida:
        with Session(self._motor) as sesion:
            fila = sesion.get(PedidoFila, pedido_id)
            if fila is None:
                raise PedidoNoEncontrado(pedido_id)
            fila.estado = estado
            if cancelado_por is not None:
                fila.cancelado_por = cancelado_por
            if compensacion_pendiente is not None:
                fila.compensacion_pendiente = compensacion_pendiente
            sesion.add(fila)
            sesion.commit()
            sesion.refresh(fila)
            return _a_salida(fila)

    def eliminar(self, pedido_id: str) -> None:
        with Session(self._motor) as sesion:
            fila = sesion.get(PedidoFila, pedido_id)
            if fila is None:
                raise PedidoNoEncontrado(pedido_id)
            if fila.estado not in {"CANCELADO", "ANULADO"}:
                raise ConflictoEstadoPedido("Solo se puede eliminar un pedido en estado CANCELADO o ANULADO")
            sesion.delete(fila)
            sesion.commit()
