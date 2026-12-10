import pytest
import schemathesis
from hypothesis import settings
from schemathesis.specs.openapi.checks import (
    content_type_conformance,
    response_schema_conformance,
    status_code_conformance,
)


@pytest.fixture
def api_schema(cliente):
    return schemathesis.openapi.from_asgi("/openapi.json", cliente.app)


schema = schemathesis.pytest.from_fixture("api_schema").include(
    method="GET", path_regex=r"^/api/v1/productos(?:/|$)"
)


@schema.parametrize()
@settings(max_examples=20, derandomize=True, deadline=None)
def test_lecturas_cumplen_openapi(case):
    case.call_and_validate(
        checks=(
            status_code_conformance,
            content_type_conformance,
            response_schema_conformance,
        )
    )
