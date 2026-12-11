"""Configuración externalizada de ms-pagos (factor III).

Todos los valores se leen de variables de entorno con prefijo ``PAGOS_``.
Los valores por defecto son seguros para trabajar en local; nunca de producción.
Un valor inválido impide el arranque (``ValidationError``).
"""

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

NIVELES_LOG = {"DEBUG", "INFO", "WARNING", "ERROR"}


class Configuracion(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PAGOS_",
        env_file=".env",
        extra="ignore",
    )

    # Campos comunes obligatorios (CONVENCIONES §5)
    entorno: Literal["local", "dev", "test", "prod"] = "local"
    nivel_log: str = "INFO"
    docs_habilitada: bool = True

    # Dependencias (modo estático: URL por configuración, nunca fijas en el código)
    modo_descubrimiento: Literal["estatico", "consul"] = "estatico"
    url_catalogo: str = "http://localhost:8001/api/v1"
    url_inventario: str = "http://localhost:8002/api/v1"

    # Persistencia (Parcial 2, CONVENCIONES-P2 §3)
    tipo_repositorio: Literal["memoria", "sql"] = "sql"
    url_bd: str = "sqlite:///./data/ms-pagos.db"
    pagina_tamano_maximo: int = Field(default=100, ge=1, le=100)

    # Seguridad (Parcial 2, semana 7). Nada de esto va fijo en el código.
    seguridad_activa: bool = True
    jwks_url: str = "http://localhost:8090/realms/mercadoandino/protocol/openid-connect/certs"
    emisor: str = "http://localhost:8090/realms/mercadoandino"
    audiencia: str = "mercadoandino-api"

    # Observabilidad (Parcial 2, semana 6). Vacío = las trazas no se exportan
    # (igual se generan, para que los registros lleven trace_id).
    otlp_endpoint: str | None = None

    # Resiliencia (Parcial 2, semana 5)
    reintentos_max: int = Field(default=3, ge=1, le=5)
    breaker_fallos: int = Field(default=5, ge=1)
    breaker_reset_segundos: float = Field(default=30.0, gt=0)
    mamparo_max_concurrentes: int = Field(default=20, ge=1)

    # Registro en Consul (variables comunes, sin prefijo; vacío = no se registra)
    consul_url: str | None = Field(default=None, validation_alias="CONSUL_URL")
    nombre_servicio: str = Field(default="ms-pagos", validation_alias="NOMBRE_SERVICIO")
    host_anunciado: str = Field(default="ms-pagos", validation_alias="HOST_ANUNCIADO")
    peso_servicio: int = Field(default=1, ge=1, validation_alias="PESO_SERVICIO")

    # Reglas de negocio
    monto_maximo: Decimal = Field(default=Decimal("1000000.00"), gt=0)
    cargar_datos_ejemplo: bool = False

    # Red: el puerto NO va fijo en el código ni en el Dockerfile.
    # Se lee de PUERTO_SERVICIO (convención común, CONVENCIONES §5) o de PAGOS_PUERTO.
    host: str = "0.0.0.0"
    puerto: int = Field(
        default=8004,
        ge=1,
        le=65535,
        validation_alias=AliasChoices("PUERTO_SERVICIO", "PAGOS_PUERTO"),
    )

    # Apagado elegante: al recibir SIGTERM, uvicorn deja de aceptar conexiones y
    # espera hasta este tiempo a que terminen las autorizaciones en curso.
    # Debe ser menor que terminationGracePeriodSeconds del Deployment (k8s/).
    apagado_segundos: int = Field(default=20, ge=1, le=120)

    # Cliente HTTP (CONVENCIONES §8)
    timeout_connect: float = Field(default=2.0, gt=0)
    timeout_read: float = Field(default=3.0, gt=0)
    timeout_write: float = Field(default=2.0, gt=0)
    timeout_pool: float = Field(default=1.0, gt=0)
    max_conexiones: int = Field(default=20, ge=1)
    max_conexiones_keepalive: int = Field(default=10, ge=0)

    @field_validator("nivel_log")
    @classmethod
    def validar_nivel_log(cls, valor: str) -> str:
        normalizado = valor.strip().upper()
        if normalizado not in NIVELES_LOG:
            raise ValueError(f"nivel_log debe ser uno de {sorted(NIVELES_LOG)}")
        return normalizado

    @field_validator("url_catalogo", "url_inventario")
    @classmethod
    def quitar_barra_final(cls, valor: str) -> str:
        return valor.rstrip("/")

    @model_validator(mode="after")
    def sin_docs_en_prod(self) -> "Configuracion":
        if self.entorno == "prod":
            self.docs_habilitada = False
        return self

    @model_validator(mode="after")
    def seguridad_no_se_apaga_fuera_de_local(self) -> "Configuracion":
        # Falla temprano: un servicio de dev o prod jamás arranca sin validar tokens.
        if self.entorno in {"dev", "prod"} and not self.seguridad_activa:
            raise ValueError("seguridad_activa=false solo se permite en local y test")
        return self


@lru_cache
def get_configuracion() -> Configuracion:
    """Una sola lectura del entorno por proceso."""
    return Configuracion()
