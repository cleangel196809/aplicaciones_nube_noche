from pydantic import BaseModel, ConfigDict, Field, model_validator


class ProductoCrear(BaseModel):
    sku: str = Field(min_length=1, max_length=40)
    nombre: str = Field(min_length=1, max_length=120)
    descripcion: str = Field(default="", max_length=500)
    categoria: str = Field(min_length=1, max_length=60)
    precio: float = Field(gt=0)


class ProductoReemplazar(BaseModel):
    nombre: str = Field(min_length=1, max_length=120)
    descripcion: str = Field(default="", max_length=500)
    categoria: str = Field(min_length=1, max_length=60)
    precio: float = Field(gt=0)


class ProductoActualizar(BaseModel):
    nombre: str | None = Field(default=None, min_length=1, max_length=120)
    descripcion: str | None = Field(default=None, max_length=500)
    categoria: str | None = Field(default=None, min_length=1, max_length=60)
    precio: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _al_menos_un_campo(self) -> "ProductoActualizar":
        if not self.model_fields_set:
            raise ValueError("Envie al menos un campo para actualizar")
        if any(getattr(self, campo) is None for campo in self.model_fields_set):
            raise ValueError("Los campos a actualizar no pueden ser nulos")
        return self


class ProductoRespuesta(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sku: str
    nombre: str
    descripcion: str
    categoria: str
    precio: float
    activo: bool = True


class ErrorDeCampo(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class ErrorDeConsulta(BaseModel):
    detail: str | list[ErrorDeCampo]
