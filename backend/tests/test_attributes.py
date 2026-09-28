import runpy
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Table
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.api.v1.routes.attributes import router as attribute_router
from app.database.session import get_database_session
from app.main import create_application
from app.models.attributes import (
    AttributeChoice,
    AttributeDefinition,
    CategoryAttributeAssignment,
    ProductAttributeValue,
    ProductDescription,
)
from app.schemas.attributes import (
    AttributeCreateRequest,
    ProductAttributeInput,
    ReplaceProductAttributesRequest,
    ReplaceTemplateRequest,
    TemplateAssignmentInput,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.attribute_value_rules import typed_field, validate_replacement_values
from app.services.catalog_errors import CatalogValidationError
from app.services.description_document import validate_document


def test_product_attribute_input_rejects_float_and_duplicate_selections() -> None:
    attribute_id = uuid4()
    with pytest.raises(ValidationError):
        ProductAttributeInput(attribute_definition_id=attribute_id, decimal_value=1.25)  # type: ignore[arg-type]
    assert ProductAttributeInput(
        attribute_definition_id=attribute_id, decimal_value=Decimal("1.250000")
    ).decimal_value == Decimal("1.250000")
    choice_id = uuid4()
    with pytest.raises(ValidationError):
        ProductAttributeInput(
            attribute_definition_id=attribute_id, choice_ids=[choice_id, choice_id]
        )


def test_request_rejects_duplicate_attributes_and_excessive_selections() -> None:
    attribute_id = uuid4()
    value = ProductAttributeInput(attribute_definition_id=attribute_id, boolean_value=False)
    with pytest.raises(ValidationError):
        ReplaceProductAttributesRequest(expected_version=1, values=[value, value])
    with pytest.raises(ValidationError):
        ReplaceProductAttributesRequest(
            expected_version=1,
            values=[
                ProductAttributeInput(
                    attribute_definition_id=attribute_id,
                    choice_ids=[uuid4() for _ in range(101)],
                )
            ],
        )
    with pytest.raises(ValidationError):
        ReplaceTemplateRequest(
            expected_version=1,
            assignments=[
                TemplateAssignmentInput(attribute_definition_id=attribute_id),
                TemplateAssignmentInput(attribute_definition_id=attribute_id),
            ],
        )
    shared_choice = uuid4()
    with pytest.raises(ValidationError, match="Duplicate choice IDs"):
        ReplaceProductAttributesRequest(
            expected_version=1,
            values=[
                ProductAttributeInput(attribute_definition_id=uuid4(), choice_id=shared_choice),
                ProductAttributeInput(attribute_definition_id=uuid4(), choice_id=shared_choice),
            ],
        )


def test_service_boundary_rejects_unvalidated_attribute_values() -> None:
    attribute_id = uuid4()
    choice_id = uuid4()
    forged = ProductAttributeInput.model_construct(
        attribute_definition_id=attribute_id, integer_value=True
    )
    with pytest.raises(CatalogValidationError):
        typed_field(forged, "integer")
    forged = ProductAttributeInput.model_construct(
        attribute_definition_id=attribute_id, decimal_value=1.25
    )
    with pytest.raises(CatalogValidationError):
        typed_field(forged, "decimal")
    forged = ProductAttributeInput.model_construct(
        attribute_definition_id=attribute_id, date_value="2026-01-01"
    )
    with pytest.raises(CatalogValidationError):
        typed_field(forged, "date")
    assert typed_field(
        ProductAttributeInput(attribute_definition_id=attribute_id, date_value=date(2026, 1, 1)),
        "date",
    )[1] == date(2026, 1, 1)
    with pytest.raises(CatalogValidationError, match="Duplicate attribute IDs"):
        validate_replacement_values(
            [
                ProductAttributeInput(attribute_definition_id=attribute_id, choice_id=choice_id),
                ProductAttributeInput(attribute_definition_id=attribute_id, choice_id=uuid4()),
            ]
        )
    with pytest.raises(CatalogValidationError, match="Duplicate choice IDs"):
        validate_replacement_values(
            [
                ProductAttributeInput(attribute_definition_id=attribute_id, choice_id=choice_id),
                ProductAttributeInput(attribute_definition_id=uuid4(), choice_id=choice_id),
            ]
        )
    with pytest.raises(CatalogValidationError):
        validate_replacement_values(
            [
                ProductAttributeInput.model_construct(
                    attribute_definition_id=attribute_id, choice_ids=[choice_id, choice_id]
                )
            ]
        )
    with pytest.raises(CatalogValidationError):
        validate_replacement_values(
            [
                ProductAttributeInput(attribute_definition_id=uuid4(), boolean_value=True)
                for _ in range(101)
            ]
        )
    validate_replacement_values([])


@pytest.mark.parametrize(
    ("data_type", "field", "value"),
    [
        ("short_text", "short_text_value", "cotton"),
        ("long_text", "long_text_value", "care instructions"),
        ("integer", "integer_value", 42),
        ("decimal", "decimal_value", Decimal("12.345678")),
        ("boolean", "boolean_value", False),
        ("date", "date_value", date(2026, 1, 1)),
        ("single_choice", "choice_id", uuid4()),
        ("multiple_choice", "choice_ids", [uuid4(), uuid4()]),
    ],
)
def test_service_boundary_accepts_each_supported_type(
    data_type: str, field: str, value: object
) -> None:
    item = ProductAttributeInput.model_construct(attribute_definition_id=uuid4())
    setattr(item, field, value)
    assert typed_field(item, data_type) == (field, value)
    validate_replacement_values([item])


def test_authoritative_fields_are_excluded() -> None:
    with pytest.raises(ValidationError):
        AttributeCreateRequest(
            code="material",
            name="Material",
            data_type="short_text",
            store_id=uuid4(),  # type: ignore[call-arg]
        )


def test_document_normalizes_marks_and_derives_plain_text() -> None:
    document = {
        "type": "doc",
        "content": [
            {
                "type": "heading",
                "attrs": {"level": 2},
                "content": [{"type": "text", "text": "Details", "marks": [{"type": "bold"}]}],
            },
            {
                "type": "paragraph",
                "content": [
                    {
                        "type": "text",
                        "text": "OpenAI",
                        "marks": [
                            {"type": "underline"},
                            {"type": "link", "attrs": {"href": "HTTPS://example.com/path"}},
                        ],
                    },
                    {"type": "hard_break"},
                    {"type": "text", "text": "second line"},
                ],
            },
            {"type": "paragraph", "content": []},
            {
                "type": "bullet_list",
                "content": [
                    {
                        "type": "list_item",
                        "content": [
                            {"type": "paragraph", "content": [{"type": "text", "text": "First"}]}
                        ],
                    },
                ],
            },
        ],
    }
    normalized, plain = validate_document(document)
    assert plain == "Details\nOpenAI\nsecond line\n\n- First"
    assert normalized["content"][1]["content"][0]["marks"][0]["type"] == "link"


def test_empty_document_and_intentional_empty_paragraph() -> None:
    assert validate_document({"type": "doc", "content": []}) == (
        {"type": "doc", "content": []},
        "",
    )
    normalized, plain = validate_document(
        {
            "type": "doc",
            "content": [
                {"type": "paragraph", "content": []},
                {"type": "paragraph", "content": [{"type": "text", "text": "Next"}]},
            ],
        }
    )
    assert normalized["content"][0]["content"] == []
    assert plain == "\nNext"


@pytest.mark.parametrize(
    "document",
    [
        {"type": "doc", "content": [{"type": "iframe", "src": "https://example.com"}]},
        {
            "type": "doc",
            "content": [
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": "x", "marks": [{"type": "script"}]}],
                }
            ],
        },
        {
            "type": "doc",
            "content": [
                {
                    "type": "paragraph",
                    "content": [
                        {
                            "type": "text",
                            "text": "x",
                            "marks": [{"type": "link", "attrs": {"href": "javascript:alert(1)"}}],
                        }
                    ],
                }
            ],
        },
        {"type": "doc", "content": [{"type": "heading", "attrs": {"level": 1}, "content": []}]},
        {
            "type": "doc",
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": "x" * 50001}]}],
        },
        {
            "type": "doc",
            "content": [
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": "x"} for _ in range(1001)],
                }
            ],
        },
    ],
)
def test_document_rejects_unsafe_or_unbounded_content(document: dict) -> None:
    with pytest.raises(CatalogValidationError, match="Invalid structured description"):
        validate_document(document)


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        "data:text/html;base64,PHNjcmlwdD4=",
        "file:///etc/passwd",
        "vbscript:msgbox(1)",
        " https://example.com",
        "\thttps://example.com",
        "https://example.com:invalid/path",
        "https://example.com:",
        "https://[broken/path",
        "https://exa^mple.com/path",
        "https://-invalid.example/path",
        "https://@example.com/path",
        "https://example.com/" + "a" * 2048,
    ],
)
def test_document_rejects_unsafe_links_without_echoing_them(url: str) -> None:
    document = {
        "type": "doc",
        "content": [
            {
                "type": "paragraph",
                "content": [
                    {
                        "type": "text",
                        "text": "secret description",
                        "marks": [{"type": "link", "attrs": {"href": url}}],
                    }
                ],
            }
        ],
    }
    with pytest.raises(CatalogValidationError) as error:
        validate_document(document)
    assert str(error.value) == "Invalid structured description"


@pytest.mark.parametrize("level", [True, 2.0, "2", 1, 5, None])
def test_document_rejects_non_integer_or_unsupported_heading_level(level: object) -> None:
    with pytest.raises(CatalogValidationError):
        validate_document(
            {
                "type": "doc",
                "content": [{"type": "heading", "attrs": {"level": level}, "content": []}],
            }
        )


def test_document_rejects_unexpected_attributes_nesting_depth_and_size() -> None:
    invalid_documents = [
        {"type": "doc", "content": [], "attrs": {}},
        {"type": "doc", "content": [{"type": "paragraph", "content": [], "attrs": {}}]},
        {"type": "doc", "content": [{"type": "list_item", "content": []}]},
        {
            "type": "doc",
            "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": "x", "attrs": {}}]}
            ],
        },
        {
            "type": "doc",
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": "é" * 33000}]}],
        },
    ]
    nested: dict = {"type": "paragraph", "content": []}
    for _ in range(5):
        nested = {"type": "bullet_list", "content": [{"type": "list_item", "content": [nested]}]}
    invalid_documents.append({"type": "doc", "content": [nested]})
    for document in invalid_documents:
        with pytest.raises(CatalogValidationError):
            validate_document(document)


def test_description_validation_response_does_not_echo_content() -> None:
    application = create_application()
    route = next(
        route
        for route in attribute_router.routes
        if getattr(route, "path", "").endswith("/description")
        and "PUT" in getattr(route, "methods", set())
    )
    store_id = uuid4()
    dependency = route.dependant.dependencies[0].call  # type: ignore[attr-defined]
    application.dependency_overrides[dependency] = lambda: StoreAccessContext(
        store_id=store_id,
        principal_user_id=uuid4(),
        role=None,
        permissions=frozenset({Permission.PRODUCT_MANAGE}),
        authorization_scope="platform",
    )
    application.dependency_overrides[get_database_session] = lambda: None
    client = TestClient(application)
    response = client.put(
        f"/api/v1/admin/stores/{store_id}/products/{uuid4()}/description",
        json={
            "expected_version": 1,
            "document": {"type": "doc", "content": []},
            "plain_text": "private content",
        },
    )
    assert response.status_code == 422
    assert "private content" not in response.text


def test_migration_ddl_matches_mapped_phase3e_tables() -> None:
    migration = runpy.run_path(
        str(
            Path(__file__).resolve().parents[1]
            / "alembic"
            / "versions"
            / "0011_attributes_and_descriptions.py"
        )
    )
    dialect = postgresql.dialect()
    statements = []
    for model in (
        AttributeDefinition,
        AttributeChoice,
        CategoryAttributeAssignment,
        ProductAttributeValue,
        ProductDescription,
    ):
        table = model.__table__
        assert isinstance(table, Table)
        table_ddl = str(CreateTable(table).compile(dialect=dialect)).strip() + ";"
        if model is ProductDescription:
            table_ddl = table_ddl.replace(
                "\n\tsearch_vector TSVECTOR GENERATED ALWAYS AS "
                "(to_tsvector('simple'::regconfig, coalesce(plain_text, ''))) "
                "STORED NOT NULL, ",
                "",
            )
        statements.append(table_ddl)
        statements.extend(
            str(CreateIndex(index).compile(dialect=dialect)).strip() + ";"
            for index in sorted(table.indexes, key=lambda item: str(item.name))
            if index.name != "ix_product_descriptions_search_vector"
        )
    assert migration["DDL"] == tuple(statements)
