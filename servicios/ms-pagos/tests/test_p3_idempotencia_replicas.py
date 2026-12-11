"""Proyecto final · F3: un rollout nunca duplica un cobro.

Durante un ``RollingUpdate`` conviven pods viejos y nuevos, y un reintento del
cliente puede caer en otro pod. Aquí dos «pods» son dos instancias del servicio
con su propio candado en memoria, pero **la misma base** (como en Kubernetes con
PostgreSQL). La clave se reserva en la base antes de cobrar: solo uno gana.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlmodel import SQLModel

from app.errores import DependenciaNoDisponible, SolicitudEnCurso, StockInsuficiente
from app.repositorios.memoria import AlmacenIdempotenciaMemoria, RepositorioAutorizacionesMemoria
from app.repositorios.sql import AlmacenIdempotenciaSQL, RepositorioAutorizacionesSQL, crear_motor
from app.servicios.autorizaciones import ServicioAutorizaciones, SolicitudAutorizacion


class CatalogoLento:
    """Catálogo que tarda: abre la ventana en la que dos pods compiten."""

    def __init__(self, demora: float = 0.05) -> None:
        self.llamadas = 0
        self._demora = demora

    async def precio(self, sku: str) -> Decimal:
        self.llamadas += 1
        await asyncio.sleep(self._demora)
        return Decimal("38500.00")


class InventarioFijo:
    def __init__(self, disponible: int = 100, falla: Exception | None = None) -> None:
        self._disponible = disponible
        self._falla = falla

    async def disponible(self, sku: str) -> int:
        if self._falla is not None:
            raise self._falla
        return self._disponible


SOLICITUD = SolicitudAutorizacion("CAF-001", 2, "tarjeta")


def pod(repo, idem, catalogo=None, inventario=None) -> ServicioAutorizaciones:
    return ServicioAutorizaciones(
        catalogo or CatalogoLento(),
        inventario or InventarioFijo(),
        repo,
        idem,
        Decimal("1000000.00"),
    )


# En CI se define PAGOS_PRUEBAS_URL_PG (contenedor de servicio PostgreSQL): la misma
# prueba corre contra la base real del clúster. Sin la variable, solo con SQLite.
URL_PG = os.environ.get("PAGOS_PRUEBAS_URL_PG")


@pytest.fixture(params=["sqlite", "postgresql"])
def base_compartida(request, tmp_path):
    """Una base que ven los dos «pods»: SQLite en archivo, o PostgreSQL como en kind."""
    if request.param == "sqlite":
        return crear_motor(f"sqlite:///{tmp_path / 'pagos.db'}")
    if not URL_PG:
        pytest.skip("sin PAGOS_PRUEBAS_URL_PG: la variante PostgreSQL corre en CI")
    motor = crear_motor(URL_PG)
    SQLModel.metadata.drop_all(motor)  # base limpia: la prueba no depende de corridas previas
    SQLModel.metadata.create_all(motor)
    return motor


async def test_dos_pods_con_la_misma_clave_cobran_una_sola_vez(base_compartida):
    repo = RepositorioAutorizacionesSQL(base_compartida)
    # Cada pod tiene SU almacén (su candado en memoria), pero la misma base.
    pod_a = pod(repo, AlmacenIdempotenciaSQL(base_compartida))
    pod_b = pod(repo, AlmacenIdempotenciaSQL(base_compartida))

    a, b = await asyncio.gather(
        pod_a.autorizar(SOLICITUD, clave_idempotencia="rollout-1"),
        pod_b.autorizar(SOLICITUD, clave_idempotencia="rollout-1"),
        return_exceptions=True,
    )

    exitos = [r for r in (a, b) if not isinstance(r, BaseException)]
    en_curso = [r for r in (a, b) if isinstance(r, SolicitudEnCurso)]
    assert len(exitos) == 1 and len(en_curso) == 1  # uno cobra, el otro responde 409
    _, total = await repo.listar(estado=None, sku=None, limite=10, desplazamiento=0)
    assert total == 1  # un solo pago en la base

    # El reintento del cliente (tras Retry-After) recibe el MISMO pago.
    repetido = await pod_b.autorizar(SOLICITUD, clave_idempotencia="rollout-1")
    assert repetido.repetida is True
    assert repetido.autorizacion.autorizacion_id == exitos[0].autorizacion.autorizacion_id


async def test_si_el_cobro_falla_la_clave_queda_libre_para_reintentar():
    repo, idem = RepositorioAutorizacionesMemoria(), AlmacenIdempotenciaMemoria()
    sin_stock = pod(repo, idem, inventario=InventarioFijo(disponible=1))
    with pytest.raises(StockInsuficiente):
        await sin_stock.autorizar(SOLICITUD, clave_idempotencia="k-409")
    assert await idem.buscar("k-409") is None

    caido = pod(
        repo, idem, inventario=InventarioFijo(falla=DependenciaNoDisponible("ms-inventario"))
    )
    with pytest.raises(DependenciaNoDisponible):
        await caido.autorizar(SOLICITUD, clave_idempotencia="k-503")
    assert await idem.buscar("k-503") is None

    # Con la dependencia de vuelta, la misma clave autoriza normalmente.
    sano = pod(repo, idem)
    r = await sano.autorizar(SOLICITUD, clave_idempotencia="k-503")
    assert r.repetida is False


async def test_reserva_huerfana_de_un_pod_muerto_se_recupera():
    """Si un pod murió después de reservar y antes de cobrar, la clave no queda
    bloqueada para siempre: pasados 30 s otro pod la toma."""
    repo, idem = RepositorioAutorizacionesMemoria(), AlmacenIdempotenciaMemoria()
    hace_un_minuto = datetime.now(UTC) - timedelta(minutes=1)
    idem._claves["huerfana"] = ("id-de-un-pod-muerto", hace_un_minuto)

    r = await pod(repo, idem).autorizar(SOLICITUD, clave_idempotencia="huerfana")
    assert r.repetida is False
    assert await idem.buscar("huerfana") == r.autorizacion.autorizacion_id


async def test_reserva_reciente_sin_pago_responde_en_curso():
    repo, idem = RepositorioAutorizacionesMemoria(), AlmacenIdempotenciaMemoria()
    await idem.reservar("reciente", "id-de-otro-pod")
    with pytest.raises(SolicitudEnCurso) as error:
        await pod(repo, idem).autorizar(SOLICITUD, clave_idempotencia="reciente")
    assert error.value.encabezados() == {"Retry-After": "1"}
