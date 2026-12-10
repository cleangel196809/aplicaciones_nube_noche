from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfiguracionCatalogo(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CATALOGO_", extra="ignore")

    servicio: str = "ms-catalogo"
    replica: str = ""
    puerto: int = 8001
    entorno: Literal["local", "dev", "test", "prod"] = "local"
    nivel_log: str = "INFO"
    docs_habilitada: bool = True
    pagina_tamano_maximo: int = Field(default=50, ge=1, le=200)
    tipo_repositorio: Literal["memoria", "sql"] = "sql"
    url_bd: str = "sqlite:///./data/catalogo.db"
    seguridad_activa: bool = True
    jwks_url: str = (
        "http://localhost:8090/realms/mercadoandino/protocol/openid-connect/certs"
    )
    emisor: str = "http://localhost:8090/realms/mercadoandino"
    audiencia: str = "mercadoandino-api"
    mamparo_max_concurrentes: int = Field(default=20, ge=1)
    otlp_endpoint: str = "http://otel-collector:4317"
    consul_url: str = ""
    host_anunciado: str = "ms-catalogo"

    @field_validator("nivel_log")
    @classmethod
    def _nivel(cls, v: str) -> str:
        v = v.upper()
        if v not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ValueError("nivel_log invalido")
        return v

    @model_validator(mode="after")
    def _seguridad_no_se_apaga_en_prod(self) -> "ConfiguracionCatalogo":
        if self.entorno in {"dev", "prod"} and not self.seguridad_activa:
            raise ValueError("seguridad_activa=false solo se permite en local y test")
        return self


@lru_cache
def get_configuracion() -> ConfiguracionCatalogo:
    return ConfiguracionCatalogo()
