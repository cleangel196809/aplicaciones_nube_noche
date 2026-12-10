import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.errores import ProductoDuplicado
from app.repositorios.sql import RepositorioCatalogoSQL, crear_motor


def test_creacion_concurrente_y_persistencia_entre_conexiones():
    url = os.getenv("P3_TEST_POSTGRES_URL")
    if not url:
        pytest.skip(
            "Define P3_TEST_POSTGRES_URL para probar contra PostgreSQL temporal"
        )
    if not url.startswith("postgresql+psycopg://"):
        pytest.fail("P3_TEST_POSTGRES_URL debe indicar PostgreSQL con psycopg")

    sku = f"p3test-{uuid4().hex}"
    datos = {"sku": sku, "nombre": "Prueba P3", "precio": 12.5, "categoria": "prueba"}
    motores = [crear_motor(url) for _ in range(3)]
    repositorios = [RepositorioCatalogoSQL(motor, sembrar=False) for motor in motores]
    inicio = Barrier(len(repositorios), timeout=10)

    def intentar(repo):
        inicio.wait()
        try:
            return repo.crear(datos).sku
        except ProductoDuplicado:
            return None

    try:
        with ThreadPoolExecutor(max_workers=len(repositorios)) as pool:
            assert list(pool.map(intentar, repositorios)).count(sku) == 1
        repositorios[0].actualizar(sku, {"precio": 14.0})
        assert [repo.obtener(sku).precio for repo in repositorios] == [14.0] * len(
            repositorios
        )
    finally:
        try:
            with motores[0].begin() as conexion:
                conexion.execute(
                    text("DELETE FROM productos WHERE sku = :sku"), {"sku": sku}
                )
        finally:
            for motor in motores:
                motor.dispose()
