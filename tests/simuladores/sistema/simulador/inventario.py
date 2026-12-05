"""Simulador de ms-inventario (A02, puerto 8002).

Lo que más importa del contrato: `disponible = cantidad - reservadas`, la reserva responde
201 `{reserva_id, sku, unidades, disponible}` y, si no alcanza, 409 con las unidades reales.
ms-pedidos (consumidor) depende de esos nombres: el contrato Pact lo vigila.

Ojo, es un simulador: guarda en memoria POR RÉPLICA. Con 3 réplicas, cada una tiene su propio
stock; sirve para integrar el recorrido, no para probar consistencia entre réplicas.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import FastAPI, Path, Query, Response
from pydantic import BaseModel, Field, StringConstraints
from pydantic.types import Strict
from pydantic_settings import SettingsConfigDict

from simulador.comun import ERRORES_SEGURIDAD, ConfiguracionComun, ErrorHttp, Usuario, crear_base, errores, requiere
from simulador.datos import SEMILLAS

PUERTO = 8002


class Configuracion(ConfiguracionComun):
    model_config = SettingsConfigDict(env_prefix="INVENTARIO_", extra="ignore")
    bodega_por_defecto: str = "principal"
    # Multiplica las existencias semilla. En el contrato CAF-001 tiene 100; para la prueba de carga
    # (200 usuarios, 3 min) el ConfigMap sube la escala y así Locust mide latencia, no "stock agotado".
    escala_existencias: int = Field(default=1, ge=1, le=10_000)


Entero = Annotated[int, Strict()]
SkuRuta = Annotated[str, Path(min_length=3, max_length=20)]
IdRuta = Annotated[str, Path(min_length=1, max_length=64)]


class ExistenciaCrear(BaseModel):
    sku: Annotated[str, StringConstraints(min_length=3, max_length=20), Strict()]
    bodega: Annotated[str, StringConstraints(min_length=1, max_length=60), Strict()] | None = None
    cantidad: Annotated[Entero, Field(ge=0, le=10_000_000)]


class CantidadNueva(BaseModel):
    cantidad: Annotated[Entero, Field(ge=0, le=10_000_000)]


class AjusteCrear(BaseModel):
    delta: Annotated[Entero, Field(ge=-10_000_000, le=10_000_000)]  # positivo entra mercancía, negativo sale
    motivo: Annotated[str, StringConstraints(min_length=1, max_length=120), Strict()]


class ReservaCrear(BaseModel):
    unidades: Annotated[Entero, Field(ge=1, le=1000)]  # reserva_maxima_unidades del contrato


class ExistenciaRespuesta(BaseModel):
    sku: str
    bodega: str
    cantidad: int
    reservadas: int
    disponible: int


class ReservaRespuesta(BaseModel):
    reserva_id: str
    sku: str
    unidades: int
    disponible: int


class AjusteRespuesta(BaseModel):
    ajuste_id: str
    sku: str
    delta: int
    motivo: str
    cantidad_resultante: int
    registrado_en: str


class Replica(BaseModel):
    instancia: str
    puerto: int


def crear_app(config: Configuracion | None = None, **opciones: Any) -> FastAPI:
    config = config or Configuracion()
    app = crear_base("ms-inventario", "Inventario", config, **opciones)
    existencias: dict[str, dict[str, Any]] = {}
    reservas: dict[str, dict[str, Any]] = {}
    ajustes: dict[str, list[dict[str, Any]]] = {}
    # Los estados del proveedor del contrato Pact (tests/contrato) preparan los datos aquí mismo
    app.state.existencias = existencias
    app.state.reservas = reservas
    if config.cargar_datos_ejemplo:
        for semilla in SEMILLAS:
            existencias[semilla.sku] = {
                "sku": semilla.sku,
                "bodega": config.bodega_por_defecto,
                "cantidad": semilla.existencias * config.escala_existencias,
                "reservadas": 0,
            }

    def buscar(sku: str) -> dict[str, Any]:
        if sku not in existencias:
            raise ErrorHttp(404, f"No existe existencia para el SKU {sku}")
        return existencias[sku]

    def vista(existencia: dict[str, Any]) -> dict[str, Any]:
        return {**existencia, "disponible": existencia["cantidad"] - existencia["reservadas"]}

    def no_bajar_de_lo_reservado(existencia: dict[str, Any], cantidad: int) -> None:
        if cantidad < existencia["reservadas"]:
            raise ErrorHttp(
                409,
                f"La cantidad de {existencia['sku']} no puede quedar por debajo de lo reservado",
                extra={"sku": existencia["sku"], "reservadas": existencia["reservadas"]},
            )

    # Qué réplica atendió: con el Service delante se ve el reparto entre los 3 pods
    @app.get("/api/v1/diagnostico", response_model=Replica, tags=["salud"])
    async def replica() -> dict[str, Any]:
        return {"instancia": app.state.instancia, "puerto": PUERTO}

    @app.get(
        "/api/v1/existencias",
        response_model=list[ExistenciaRespuesta],
        responses=ERRORES_SEGURIDAD,
        tags=["existencias"],
    )
    async def listar(
        _usuario: Annotated[Usuario, requiere("inventario:leer")],
        response: Response,
        bodega: Annotated[str | None, Query(max_length=60)] = None,
        limite: Annotated[int, Query(ge=1, le=100)] = 20,
        desplazamiento: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    ) -> list[dict[str, Any]]:
        filas = [vista(e) for e in existencias.values() if bodega in (None, e["bodega"])]
        response.headers["X-Total-Count"] = str(len(filas))
        return filas[desplazamiento : desplazamiento + limite]

    @app.post(
        "/api/v1/existencias",
        status_code=201,
        response_model=ExistenciaRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(409)},
        tags=["existencias"],
    )
    async def crear(
        entrada: ExistenciaCrear, _usuario: Annotated[Usuario, requiere("inventario:ajustar")]
    ) -> dict[str, Any]:
        if entrada.sku in existencias:
            raise ErrorHttp(409, f"Ya existe existencia para el SKU {entrada.sku}")
        existencias[entrada.sku] = {
            "sku": entrada.sku,
            "bodega": entrada.bodega or config.bodega_por_defecto,
            "cantidad": entrada.cantidad,
            "reservadas": 0,
        }
        return vista(existencias[entrada.sku])

    @app.get(
        "/api/v1/existencias/{sku}",
        response_model=ExistenciaRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["existencias"],
    )
    async def obtener(sku: SkuRuta, _usuario: Annotated[Usuario, requiere("inventario:leer")]) -> dict[str, Any]:
        return vista(buscar(sku))

    @app.put(
        "/api/v1/existencias/{sku}",
        response_model=ExistenciaRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404, 409)},
        tags=["existencias"],
    )
    async def reemplazar(
        sku: SkuRuta, entrada: CantidadNueva, _usuario: Annotated[Usuario, requiere("inventario:ajustar")]
    ) -> dict[str, Any]:
        existencia = buscar(sku)
        no_bajar_de_lo_reservado(existencia, entrada.cantidad)
        existencia["cantidad"] = entrada.cantidad
        return vista(existencia)

    @app.delete(
        "/api/v1/existencias/{sku}",
        status_code=204,
        responses={**ERRORES_SEGURIDAD, **errores(404, 409)},
        tags=["existencias"],
    )
    async def eliminar(sku: SkuRuta, _usuario: Annotated[Usuario, requiere("inventario:ajustar")]) -> None:
        existencia = buscar(sku)
        if existencia["reservadas"] > 0:
            raise ErrorHttp(409, f"El SKU {sku} tiene reservas activas", extra={"sku": sku})
        del existencias[sku]

    @app.post(
        "/api/v1/existencias/{sku}/ajustes",
        status_code=201,
        response_model=AjusteRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404, 409)},
        tags=["ajustes"],
    )
    async def ajustar(
        sku: SkuRuta, entrada: AjusteCrear, _usuario: Annotated[Usuario, requiere("inventario:ajustar")]
    ) -> dict[str, Any]:
        existencia = buscar(sku)
        nueva = existencia["cantidad"] + entrada.delta
        if nueva < 0:
            raise ErrorHttp(409, f"El ajuste dejaria {sku} en negativo", extra={"sku": sku})
        no_bajar_de_lo_reservado(existencia, nueva)
        existencia["cantidad"] = nueva
        ajuste = {
            "ajuste_id": str(uuid.uuid4()),
            "sku": sku,
            "delta": entrada.delta,
            "motivo": entrada.motivo,
            "cantidad_resultante": nueva,
            "registrado_en": datetime.now(UTC).isoformat(),
        }
        ajustes.setdefault(sku, []).append(ajuste)
        return ajuste

    @app.get(
        "/api/v1/existencias/{sku}/ajustes",
        response_model=list[AjusteRespuesta],
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["ajustes"],
    )
    async def listar_ajustes(
        sku: SkuRuta, _usuario: Annotated[Usuario, requiere("inventario:leer")]
    ) -> list[dict[str, Any]]:
        buscar(sku)
        return ajustes.get(sku, [])

    @app.post(
        "/api/v1/existencias/{sku}/reservas",
        status_code=201,
        response_model=ReservaRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404, 409)},
        tags=["reservas"],
    )
    async def reservar(
        sku: SkuRuta, entrada: ReservaCrear, _usuario: Annotated[Usuario, requiere("inventario:reservar")]
    ) -> dict[str, Any]:
        existencia = buscar(sku)
        disponible = existencia["cantidad"] - existencia["reservadas"]
        if entrada.unidades > disponible:
            # 409 con las unidades REALES: el cliente sabe cuánto sí puede pedir (CONVENCIONES §6)
            raise ErrorHttp(
                409,
                f"Stock insuficiente para {sku}",
                extra={"sku": sku, "solicitado": entrada.unidades, "disponible": disponible},
            )
        # Entre leer el disponible y sumar la reserva no hay ningún await: nadie se cuela en medio
        existencia["reservadas"] += entrada.unidades
        reserva: dict[str, Any] = {"reserva_id": str(uuid.uuid4()), "sku": sku, "unidades": entrada.unidades}
        reservas[reserva["reserva_id"]] = reserva
        return {**reserva, "disponible": disponible - entrada.unidades}

    @app.get(
        "/api/v1/existencias/{sku}/reservas",
        response_model=list[ReservaRespuesta],
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["reservas"],
    )
    async def listar_reservas(
        sku: SkuRuta, _usuario: Annotated[Usuario, requiere("inventario:leer")]
    ) -> list[dict[str, Any]]:
        disponible = vista(buscar(sku))["disponible"]
        return [{**r, "disponible": disponible} for r in reservas.values() if r["sku"] == sku]

    def buscar_reserva(sku: str, reserva_id: str) -> dict[str, Any]:
        reserva = reservas.get(reserva_id)
        if reserva is None or reserva["sku"] != sku:
            raise ErrorHttp(404, f"No existe la reserva {reserva_id}")
        return reserva

    @app.get(
        "/api/v1/existencias/{sku}/reservas/{reserva_id}",
        response_model=ReservaRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["reservas"],
    )
    async def obtener_reserva(
        sku: SkuRuta, reserva_id: IdRuta, _usuario: Annotated[Usuario, requiere("inventario:leer")]
    ) -> dict[str, Any]:
        reserva = buscar_reserva(sku, reserva_id)
        return {**reserva, "disponible": vista(buscar(sku))["disponible"]}

    @app.delete(
        "/api/v1/existencias/{sku}/reservas/{reserva_id}",
        status_code=204,
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["reservas"],
    )
    async def liberar(
        sku: SkuRuta, reserva_id: IdRuta, _usuario: Annotated[Usuario, requiere("inventario:reservar")]
    ) -> None:
        reserva = buscar_reserva(sku, reserva_id)
        del reservas[reserva_id]
        existencias[sku]["reservadas"] -= reserva["unidades"]  # libera EXACTAMENTE las de esa reserva

    return app
