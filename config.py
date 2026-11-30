from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Configuracion(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PEDIDOS_", extra="ignore")

    entorno: Literal["local", "dev", "test", "prod"] = "local"
    nivel_log: str = "INFO"
    docs_habilitada: bool = True
    pagina_tamano_maximo: int = Field(default=100, ge=1, le=200)

    tipo_repositorio: Literal["memoria", "sql"] = "sql"
    url_bd: str = "sqlite:///./data/pedidos.db"

    url_catalogo: str = "http://localhost:8001"
    url_inventario: str = "http://localhost:8002"
    url_pagos: str = "http://localhost:8004"

    seguridad_activa: bool = True
    jwks_url: str = "http://localhost:8090/realms/mercadoandino/protocol/openid-connect/certs"
    emisor: str = "http://localhost:8090/realms/mercadoandino"
    audiencia: str = "mercadoandino-api"

    reintentos_max: int = Field(default=3, ge=1, le=5)
    breaker_fallos: int = Field(default=5, ge=1)
    breaker_reset_segundos: float = Field(default=30.0, gt=0)
    mamparo_max_concurrentes: int = Field(default=20, ge=1)

    otlp_endpoint: str = "http://localhost:4317"

    @field_validator("nivel_log")
    @classmethod
    def _nivel(cls, v: str) -> str:
        val = v.upper()
        if val not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ValueError("nivel_log invalido")
        return val

    @model_validator(mode="after")
    def _seguridad_en_entornos(self) -> "Configuracion":
        if self.entorno in {"dev", "prod"} and not self.seguridad_activa:
            raise ValueError("seguridad_activa=false solo se permite en local y test")
        return self


@lru_cache
def get_configuracion() -> Configuracion:
    return Configuracion()
