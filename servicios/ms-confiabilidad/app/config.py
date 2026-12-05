"""Configuración del servicio (factor III): se lee del entorno, no del código."""

# Permite almacenar en caché el resultado de la función para evitar releer las variables de entorno
from functools import lru_cache

# Permite restringir el valor de una variable a un conjunto exacto de opciones de texto
from typing import Literal

# Herramientas de Pydantic para definir restricciones avanzadas y validadores de campos
from pydantic import Field, field_validator, model_validator

# Clases base de Pydantic Settings para mapear variables de entorno a atributos de clase
from pydantic_settings import BaseSettings, SettingsConfigDict

# Conjunto constante con los niveles de registro (logs) permitidos en el sistema
NIVELES_LOG = {"DEBUG", "INFO", "WARNING", "ERROR"}


class Configuracion(BaseSettings):
    """Clase que define, lee y valida la configuración del sistema desde el entorno."""

    # Configuración del comportamiento del modelo:
    # - env_prefix: busca variables con el prefijo indicado (ej: CONFIABILIDAD_ENTORNO)
    # - extra="ignore": omite otras variables de entorno del sistema que no estén declaradas aquí
    model_config = SettingsConfigDict(env_prefix="CONFIABILIDAD_", extra="ignore")

    # ---------- Parcial 1 (semanas 1 a 4): lo que ya teníamos ----------

    # Entorno de ejecución: solo acepta uno de los 4 valores indicados (por defecto: "local")
    entorno: Literal["local", "dev", "test", "prod"] = "local"

    # Nivel predeterminado para el registro de eventos en consola/servidor
    nivel_log: str = "INFO"

    # Interruptor booleano para habilitar o deshabilitar la documentación interactiva de la API
    docs_habilitada: bool = True

    # Minutos base en un mes (43.200 min = 30 días); ge=1 exige que el valor sea mayor o igual a 1
    minutos_mes_defecto: int = Field(default=43_200, ge=1)

    # Precisión de redondeo para cálculos; ge=0 y le=10 exigen un valor entre 0 y 10
    decimales_porcentaje: int = Field(default=4, ge=0, le=10)

    # ---------- Parcial 2: persistencia (semanas 2 y 3) ----------

    # Qué repositorio usa el servicio: "sql" en dev/prod y "memoria" en las pruebas
    tipo_repositorio: Literal["memoria", "sql"] = "sql"

    # Cadena de conexión. SQLite por defecto (solo local); en Kubernetes llega desde el Secret con PostgreSQL
    url_bd: str = "sqlite:///./data/confiabilidad.db"

    # Parcial 3: segundos máximos para conectar a la base. Corto a propósito: la sonda de
    # readiness tiene 3 s de plazo y no queremos hilos colgados esperando a una base caída
    bd_timeout_conexion: int = Field(default=2, ge=1, le=30)

    # Tope de filas por página en los listados (si piden más, 422)
    pagina_tamano_maximo: int = Field(default=100, ge=1, le=200)

    # ---------- Parcial 2: seguridad (semana 7) ----------

    # Interruptor de la seguridad: solo se puede apagar en local y test (lo valida el model_validator)
    seguridad_activa: bool = True

    # Dónde Keycloak publica las claves públicas (JWKS). Nunca se copian al repositorio
    jwks_url: str = "http://localhost:8090/realms/mercadoandino/protocol/openid-connect/certs"

    # Quién emite los tokens (claim iss) y para quién son (claim aud)
    emisor: str = "http://localhost:8090/realms/mercadoandino"
    audiencia: str = "mercadoandino-api"

    # ---------- Parcial 2: resiliencia (semana 5) ----------

    # Este servicio es core y no llama a nadie, pero deja las claves del contrato comunes
    reintentos_max: int = Field(default=3, ge=1, le=5)
    breaker_fallos: int = Field(default=5, ge=1)
    breaker_reset_segundos: float = Field(default=30.0, gt=0)

    # Cuántas escrituras simultáneas aguanta el mamparo antes de responder 503 + Retry-After
    mamparo_max_concurrentes: int = Field(default=20, ge=1)

    # ---------- Parcial 2: observabilidad (semana 6) ----------

    # Dónde está el Collector de OpenTelemetry (gRPC). En compose: http://otel-collector:4317
    otlp_endpoint: str = "http://localhost:4317"

    # ---------- Parcial 2: registro en Consul (semana 4) ----------

    # Si viene vacío, el servicio no se registra (modo local). En compose: http://consul:8500
    consul_url: str = ""

    # Puerto y nombre con los que se anuncia la réplica
    puerto_servicio: int = Field(default=8005, ge=1, le=65535)
    host_anunciado: str = "localhost"

    @field_validator("nivel_log")
    @classmethod
    def validar_nivel_log(cls, valor: str) -> str:
        """Valida y normaliza el campo 'nivel_log' antes de asignarlo."""
        # Convierte el texto recibido a mayúsculas para evitar fallas por minúsculas (ej: "info" -> "INFO")
        valor = valor.upper()

        # Comprueba si el nivel existe dentro del conjunto de valores permitidos
        if valor not in NIVELES_LOG:
            raise ValueError(f"nivel_log debe ser uno de {sorted(NIVELES_LOG)}")

        # Retorna el valor ya transformado y validado
        return valor

    @model_validator(mode="after")
    def seguridad_no_se_apaga_en_prod(self) -> "Configuracion":
        """Falla temprano: un servicio en dev o prod jamás arranca sin seguridad."""
        if self.entorno in {"dev", "prod"} and not self.seguridad_activa:
            raise ValueError("seguridad_activa=false solo se permite en local y test")
        return self

    @model_validator(mode="after")
    def base_compartida_en_dev_y_prod(self) -> "Configuracion":
        """Parcial 3: con 3 réplicas, SQLite dejaría una base distinta en cada pod.

        Por eso en dev y prod el servicio NO arranca con SQLite (fallo temprano, factor III):
        las réplicas no guardan estado propio y todas ven la misma base PostgreSQL.
        """
        if self.entorno in {"dev", "prod"} and self.tipo_repositorio == "sql" and self.url_bd.startswith("sqlite"):
            raise ValueError("en dev y prod url_bd debe apuntar a PostgreSQL (las réplicas comparten la base)")
        return self


@lru_cache
def get_configuracion() -> Configuracion:
    """Crea y almacena en caché una instancia única de la configuración (Singleton)."""
    # Al usar @lru_cache, la primera llamada lee el entorno y las siguientes reutilizan el objeto en memoria
    return Configuracion()
