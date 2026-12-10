from pathlib import Path
from typing import Protocol, TypedDict

from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlmodel import Field, Session, SQLModel, col, create_engine, func, select

from app.config import ConfiguracionCatalogo
from app.errores import ProductoDuplicado, ProductoNoEncontrado, ProductoYaActivo


class ProductoTabla(SQLModel, table=True):
    __tablename__ = "productos"

    sku: str = Field(primary_key=True, max_length=40)
    nombre: str = Field(max_length=120, index=True)
    descripcion: str = Field(default="", max_length=500)
    categoria: str = Field(max_length=60, index=True)
    precio: float = Field(gt=0)
    activo: bool = Field(default=True, index=True)


class DatosSemilla(TypedDict):
    sku: str
    nombre: str
    descripcion: str
    categoria: str
    precio: float
    activo: bool


SEMILLA: list[DatosSemilla] = [
    {
        "sku": "CAF-001",
        "nombre": "Cafe de Origen Colombiano 500g",
        "descripcion": "Tostion media de altura",
        "categoria": "cafe",
        "precio": 18000.0,
        "activo": True,
    }
]

# Identificador fijo del arranque de catálogo dentro de esta base de datos.
BLOQUEO_ARRANQUE = 70673001


class RepositorioCatalogo(Protocol):
    def listar(
        self,
        categoria,
        q,
        precio_min,
        precio_max,
        incluir_inactivos,
        limite,
        desplazamiento,
    ) -> tuple[list[ProductoTabla], int]: ...
    def obtener(self, sku: str, incluir_inactivos: bool = False) -> ProductoTabla: ...
    def crear(self, datos: dict) -> ProductoTabla: ...
    def reemplazar(self, sku: str, datos: dict) -> ProductoTabla: ...
    def actualizar(self, sku: str, cambios: dict) -> ProductoTabla: ...
    def desactivar(self, sku: str) -> None: ...
    def restaurar(self, sku: str) -> ProductoTabla: ...
    def contar_activos(self) -> int: ...
    def ping(self) -> None: ...


def crear_motor(url: str):
    es_sqlite = url.startswith("sqlite")
    kw: dict = {}
    if es_sqlite:
        kw["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kw["poolclass"] = StaticPool
        else:
            ruta = url.replace("sqlite:///", "", 1)
            Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    elif url.startswith("postgresql"):
        kw = {
            "pool_pre_ping": True,
            "pool_timeout": 3,
            "connect_args": {
                "connect_timeout": 3,
                "options": "-c statement_timeout=4000",
            },
        }
    motor = create_engine(url, **kw)
    if es_sqlite:

        @event.listens_for(motor, "connect")
        def _pragmas(conexion, _):
            cur = conexion.cursor()
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()

    with motor.begin() as conexion:
        if motor.dialect.name == "postgresql":
            conexion.execute(
                text("SELECT pg_advisory_xact_lock(:id)"), {"id": BLOQUEO_ARRANQUE}
            )
        SQLModel.metadata.create_all(conexion)
    return motor


class RepositorioCatalogoSQL:
    def __init__(self, motor, sembrar: bool = True) -> None:
        self._motor = motor
        if sembrar:
            self._sembrar()

    def _sembrar(self) -> None:
        with Session(self._motor) as s:
            if self._motor.dialect.name == "postgresql":
                s.execute(
                    text("SELECT pg_advisory_xact_lock(:id)"), {"id": BLOQUEO_ARRANQUE}
                )
            if s.exec(select(func.count()).select_from(ProductoTabla)).one() == 0:
                for item in SEMILLA:
                    s.add(ProductoTabla(**item))
                s.commit()

    def ping(self) -> None:
        with Session(self._motor) as s:
            s.connection().exec_driver_sql("SELECT 1")

    def contar_activos(self) -> int:
        with Session(self._motor) as s:
            return s.exec(
                select(func.count())
                .select_from(ProductoTabla)
                .where(ProductoTabla.activo == True)
            ).one()

    def listar(
        self,
        categoria,
        q,
        precio_min,
        precio_max,
        incluir_inactivos,
        limite,
        desplazamiento,
    ):
        with Session(self._motor) as s:
            consulta = select(ProductoTabla)
            if categoria:
                consulta = consulta.where(ProductoTabla.categoria == categoria)
            if q:
                consulta = consulta.where(col(ProductoTabla.nombre).ilike(f"%{q}%"))
            if precio_min is not None:
                consulta = consulta.where(ProductoTabla.precio >= precio_min)
            if precio_max is not None:
                consulta = consulta.where(ProductoTabla.precio <= precio_max)
            if not incluir_inactivos:
                consulta = consulta.where(ProductoTabla.activo == True)
            total = s.exec(select(func.count()).select_from(consulta.subquery())).one()
            filas = s.exec(
                consulta.order_by(ProductoTabla.sku)
                .offset(desplazamiento)
                .limit(limite)
            ).all()
            return list(filas), total

    def obtener(self, sku: str, incluir_inactivos: bool = False) -> ProductoTabla:
        with Session(self._motor) as s:
            fila = s.get(ProductoTabla, sku)
            if fila is None or (not fila.activo and not incluir_inactivos):
                raise ProductoNoEncontrado(sku)
            return fila

    def crear(self, datos: dict) -> ProductoTabla:
        with Session(self._motor) as s:
            if s.get(ProductoTabla, datos["sku"]) is not None:
                raise ProductoDuplicado(datos["sku"])
            fila = ProductoTabla(**datos, activo=True)
            s.add(fila)
            try:
                s.commit()
            except IntegrityError as error:
                s.rollback()
                if s.get(ProductoTabla, datos["sku"]) is not None:
                    raise ProductoDuplicado(datos["sku"]) from error
                raise
            s.refresh(fila)
            return fila

    def reemplazar(self, sku: str, datos: dict) -> ProductoTabla:
        return self._modificar(sku, datos)

    def actualizar(self, sku: str, cambios: dict) -> ProductoTabla:
        cambios.pop("sku", None)
        return self._modificar(sku, cambios)

    def desactivar(self, sku: str) -> None:
        with Session(self._motor) as s:
            fila = s.get(ProductoTabla, sku, with_for_update=True)
            if fila is None or not fila.activo:
                raise ProductoNoEncontrado(sku)
            fila.activo = False
            s.add(fila)
            s.commit()

    def restaurar(self, sku: str) -> ProductoTabla:
        with Session(self._motor) as s:
            fila = s.get(ProductoTabla, sku, with_for_update=True)
            if fila is None:
                raise ProductoNoEncontrado(sku)
            if fila.activo:
                raise ProductoYaActivo(sku)
            fila.activo = True
            s.add(fila)
            s.commit()
            s.refresh(fila)
            return fila

    def _modificar(self, sku: str, cambios: dict) -> ProductoTabla:
        with Session(self._motor) as s:
            fila = s.get(ProductoTabla, sku, with_for_update=True)
            if fila is None or not fila.activo:
                raise ProductoNoEncontrado(sku)
            for campo, valor in cambios.items():
                setattr(fila, campo, valor)
            s.add(fila)
            s.commit()
            s.refresh(fila)
            return fila


class RepositorioCatalogoMemoria:
    def __init__(self, sembrar: bool = True) -> None:
        self._datos: dict[str, ProductoTabla] = {}
        if sembrar:
            for item in SEMILLA:
                p = ProductoTabla(**item)
                self._datos[p.sku] = p

    def ping(self) -> None:
        return None

    def contar_activos(self) -> int:
        return sum(1 for p in self._datos.values() if p.activo)

    def listar(
        self,
        categoria,
        q,
        precio_min,
        precio_max,
        incluir_inactivos,
        limite,
        desplazamiento,
    ):
        items = list(self._datos.values())
        if categoria:
            items = [p for p in items if p.categoria == categoria]
        if q:
            items = [p for p in items if q.lower() in p.nombre.lower()]
        if precio_min is not None:
            items = [p for p in items if p.precio >= precio_min]
        if precio_max is not None:
            items = [p for p in items if p.precio <= precio_max]
        if not incluir_inactivos:
            items = [p for p in items if p.activo]
        items.sort(key=lambda p: p.sku)
        return items[desplazamiento : desplazamiento + limite], len(items)

    def obtener(self, sku: str, incluir_inactivos: bool = False) -> ProductoTabla:
        p = self._datos.get(sku)
        if p is None or (not p.activo and not incluir_inactivos):
            raise ProductoNoEncontrado(sku)
        return p

    def crear(self, datos: dict) -> ProductoTabla:
        if datos["sku"] in self._datos:
            raise ProductoDuplicado(datos["sku"])
        p = ProductoTabla(**datos, activo=True)
        self._datos[p.sku] = p
        return p

    def reemplazar(self, sku: str, datos: dict) -> ProductoTabla:
        p = self.obtener(sku)
        for campo, valor in datos.items():
            setattr(p, campo, valor)
        return p

    def actualizar(self, sku: str, cambios: dict) -> ProductoTabla:
        p = self.obtener(sku)
        cambios.pop("sku", None)
        for campo, valor in cambios.items():
            setattr(p, campo, valor)
        return p

    def desactivar(self, sku: str) -> None:
        p = self.obtener(sku)
        p.activo = False

    def restaurar(self, sku: str) -> ProductoTabla:
        p = self._datos.get(sku)
        if p is None:
            raise ProductoNoEncontrado(sku)
        if p.activo:
            raise ProductoYaActivo(sku)
        p.activo = True
        return p


def crear_repositorio(
    cfg: ConfiguracionCatalogo, sembrar: bool = True
) -> RepositorioCatalogo:
    if cfg.tipo_repositorio == "sql":
        return RepositorioCatalogoSQL(crear_motor(cfg.url_bd), sembrar=sembrar)
    return RepositorioCatalogoMemoria(sembrar=sembrar)
