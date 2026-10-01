"""Draft, validation, preview, and atomic publishing for storefront presentation."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.collection import Collection
from app.models.media import MediaAsset
from app.models.product import Product
from app.models.storefront_configuration import (
    StorefrontConfiguration,
    StorefrontConfigurationRevision,
    StorefrontRevisionReference,
)
from app.repositories.storefront_configuration import StorefrontConfigurationRepository
from app.schemas.storefront_admin import (
    BrandingConfiguration,
    HomepageConfiguration,
    NavigationConfiguration,
    NavigationItem,
    PublicBrandAsset,
    PublicBranding,
    PublicHomepageSection,
    PublicNavigation,
    PublicNavigationItem,
    PublicStorefrontPresentation,
    StorefrontDocumentResponse,
    StorefrontDraftDocument,
    StorefrontEditorContextResponse,
    StorefrontEditorMedia,
    StorefrontEditorMediaPage,
    StorefrontEditorNamedResourcePage,
    StorefrontEditorResource,
    StorefrontEditorResourcePage,
    StorefrontLink,
    StorefrontValidationResponse,
    ThemeConfiguration,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.admin_pagination import (
    InvalidAdminCursorError,
    decode_admin_cursor,
    encode_admin_cursor,
)
from app.services.audit import AuditService


class StorefrontConfigurationNotFoundError(Exception):
    pass


class StorefrontConfigurationValidationError(Exception):
    pass


class StorefrontConfigurationConflictError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Reference:
    path: str
    target_type: str
    target_id: UUID


def _now() -> datetime:
    return datetime.now(UTC)


def _default_theme() -> ThemeConfiguration:
    return ThemeConfiguration.model_validate(
        {
            "preset": "electronics",
            "palette": {
                "background": "#FFFFFF",
                "surface": "#F3F4F6",
                "text": "#111827",
                "muted_text": "#4B5563",
                "primary": "#1D4ED8",
                "primary_text": "#FFFFFF",
                "border": "#D1D5DB",
            },
            "typography": "modern",
            "button_style": "solid",
            "corner_radius": "subtle",
            "spacing_density": "comfortable",
            "product_card_style": "bordered",
            "header_style": "minimal",
            "footer_style": "columns",
        }
    )


def default_document(store_name: str) -> StorefrontDraftDocument:
    return StorefrontDraftDocument(
        branding=BrandingConfiguration(display_name=store_name),
        theme=_default_theme(),
        navigation=NavigationConfiguration.model_validate(
            {
                "header": [
                    {
                        "key": "home",
                        "label": "Home",
                        "link": {"kind": "internal", "destination": "home"},
                    },
                    {
                        "key": "products",
                        "label": "Products",
                        "link": {"kind": "internal", "destination": "products"},
                    },
                ],
                "footer": [],
            }
        ),
        homepage=HomepageConfiguration(sections=[]),
    )


def _document_from_revision(
    revision: StorefrontConfigurationRevision,
) -> StorefrontDraftDocument:
    return StorefrontDraftDocument.model_validate_json(
        json.dumps(
            {
                "branding": revision.branding,
                "theme": revision.theme,
                "navigation": revision.navigation,
                "homepage": {"sections": revision.homepage},
            }
        )
    )


def _link_reference(link: StorefrontLink, path: str) -> Reference | None:
    if link.kind != "internal" or link.target_id is None or link.destination is None:
        return None
    target_type = {
        "product": "product",
        "category": "category",
        "collection": "collection",
    }.get(link.destination)
    return None if target_type is None else Reference(path, target_type, link.target_id)


def document_references(document: StorefrontDraftDocument) -> list[Reference]:
    references: list[Reference] = []
    for field in ("logo_asset_id", "favicon_asset_id", "social_image_asset_id"):
        identifier = getattr(document.branding, field)
        if identifier is not None:
            references.append(Reference(f"branding.{field}", "media", identifier))

    def visit_navigation(items: list[NavigationItem], prefix: str) -> None:
        for index, item in enumerate(items):
            reference = _link_reference(item.link, f"{prefix}.{index}.link")
            if reference is not None:
                references.append(reference)
            visit_navigation(item.children, f"{prefix}.{index}.children")

    visit_navigation(document.navigation.header, "navigation.header")
    visit_navigation(document.navigation.footer, "navigation.footer")
    for index, section in enumerate(document.homepage.sections):
        prefix = f"homepage.{index}"
        media_id = getattr(section, "media_asset_id", None)
        if media_id is not None:
            references.append(Reference(f"{prefix}.media", "media", media_id))
        for field, target_type in (
            ("product_ids", "product"),
            ("category_ids", "category"),
            ("collection_ids", "collection"),
        ):
            for position, identifier in enumerate(getattr(section, field, [])):
                references.append(
                    Reference(f"{prefix}.{field}.{position}", target_type, identifier)
                )
        for field in ("link", "call_to_action_link"):
            link = getattr(section, field, None)
            if link is not None:
                reference = _link_reference(link, f"{prefix}.{field}")
                if reference is not None:
                    references.append(reference)
    return references


class StorefrontConfigurationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = StorefrontConfigurationRepository(session)
        self.audit = AuditService(session)

    async def _flush(self) -> None:
        try:
            await self.session.flush()
        except IntegrityError as error:
            raise StorefrontConfigurationConflictError from error

    async def _load(
        self, context: StoreAccessContext, *, lock: bool = False
    ) -> tuple[StorefrontConfiguration | None, StorefrontDraftDocument, str]:
        store = await self.repo.store(context.store_id)
        if store is None:
            raise StorefrontConfigurationNotFoundError
        configuration = await self.repo.configuration(context.store_id, lock=lock)
        if configuration is None:
            return None, default_document(store.name), store.name
        revision = await self.repo.revision(context.store_id, configuration.draft_revision_id)
        if revision is None:
            raise StorefrontConfigurationValidationError("Draft revision is unavailable")
        return configuration, _document_from_revision(revision), store.name

    async def draft(self, context: StoreAccessContext) -> StorefrontDocumentResponse:
        context.require(Permission.PRODUCT_READ)
        configuration, document, _ = await self._load(context)
        return StorefrontDocumentResponse(
            version=0 if configuration is None else configuration.version,
            published_at=None if configuration is None else configuration.published_at,
            document=document,
        )

    async def editor_context(self, context: StoreAccessContext) -> StorefrontEditorContextResponse:
        context.require(Permission.PRODUCT_READ)
        store = await self.repo.store(context.store_id)
        if store is None:
            raise StorefrontConfigurationNotFoundError
        return StorefrontEditorContextResponse(
            store_name=store.name,
            authorization_scope=context.authorization_scope,
            role=None if context.role is None else context.role.value,
            can_manage=context.allows(Permission.STOREFRONT_MANAGE),
        )

    async def editor_resources(
        self,
        context: StoreAccessContext,
        *,
        resource_type: str,
        limit: int,
        search: str | None,
        cursor: str | None,
        selected: list[UUID],
    ) -> StorefrontEditorResourcePage:
        context.require(Permission.PRODUCT_READ)
        if resource_type not in {"media", "product", "category", "collection"}:
            raise StorefrontConfigurationValidationError("Resource type is invalid")
        normalized_search = "" if search is None else search.strip()
        if search is not None and search != normalized_search:
            raise StorefrontConfigurationValidationError("Search text must be trimmed")
        if any(ord(character) < 32 or ord(character) == 127 for character in normalized_search):
            raise StorefrontConfigurationValidationError("Search text is invalid")
        if len(set(selected)) != len(selected):
            raise StorefrontConfigurationValidationError("Selected resources must be unique")
        scope = f"storefront_resources:{context.store_id}:{resource_type}"
        try:
            decoded = decode_admin_cursor(cursor, scope=scope, search=normalized_search.casefold())
        except InvalidAdminCursorError:
            raise StorefrontConfigurationValidationError("Resource cursor is invalid") from None

        selected_ids = set(selected)
        if resource_type == "media":
            after_id = None
            if decoded is not None:
                order, after_id = decoded
                if order:
                    raise StorefrontConfigurationValidationError("Resource cursor is invalid")
            page = await self.repo.available_media_page(
                context.store_id,
                limit=limit,
                search=normalized_search,
                after_id=after_id,
            )
            selected_rows = await self.repo.media(context.store_id, selected_ids)

            def media_projection(row: MediaAsset) -> StorefrontEditorMedia:
                assert row.mime_type is not None
                assert row.width is not None and row.height is not None
                return StorefrontEditorMedia(
                    id=row.id,
                    mime_type=row.mime_type,  # type: ignore[arg-type]
                    width=row.width,
                    height=row.height,
                    created_at=row.created_at,
                )

            next_cursor = (
                encode_admin_cursor(
                    scope=scope,
                    search=normalized_search.casefold(),
                    order="",
                    identifier=page.rows[-1].id,
                )
                if page.has_more and page.rows
                else None
            )
            return StorefrontEditorMediaPage(
                resource_type="media",
                items=[media_projection(row) for row in page.rows],
                selected=[
                    media_projection(selected_rows[identifier])
                    for identifier in selected
                    if identifier in selected_rows
                ],
                next_cursor=next_cursor,
            )

        after = decoded
        if resource_type == "product":
            page = await self.repo.available_products_page(
                context.store_id,
                limit=limit,
                search=normalized_search,
                after=after,
            )
            selected_rows = await self.repo.products(context.store_id, selected_ids)
        elif resource_type == "category":
            page = await self.repo.available_categories_page(
                context.store_id,
                limit=limit,
                search=normalized_search,
                after=after,
            )
            selected_rows = await self.repo.categories(context.store_id, selected_ids)
        else:
            page = await self.repo.available_collections_page(
                context.store_id,
                limit=limit,
                search=normalized_search,
                after=after,
            )
            selected_rows = await self.repo.collections(context.store_id, selected_ids)
        next_cursor = (
            encode_admin_cursor(
                scope=scope,
                search=normalized_search.casefold(),
                order=page.rows[-1].name,
                identifier=page.rows[-1].id,
            )
            if page.has_more and page.rows
            else None
        )
        return StorefrontEditorNamedResourcePage(
            resource_type=resource_type,  # type: ignore[arg-type]
            items=[
                StorefrontEditorResource(id=row.id, name=row.name, slug=row.slug)
                for row in page.rows
            ],
            selected=[
                StorefrontEditorResource(
                    id=selected_rows[identifier].id,
                    name=selected_rows[identifier].name,
                    slug=selected_rows[identifier].slug,
                )
                for identifier in selected
                if identifier in selected_rows
            ],
            next_cursor=next_cursor,
        )

    async def _authoritative_resources(
        self, store_id: UUID, document: StorefrontDraftDocument
    ) -> tuple[
        dict[UUID, MediaAsset],
        dict[UUID, Product],
        dict[UUID, Category],
        dict[UUID, Collection],
    ]:
        references = document_references(document)
        identifiers = {
            target_type: {
                reference.target_id
                for reference in references
                if reference.target_type == target_type
            }
            for target_type in ("media", "product", "category", "collection")
        }
        media = await self.repo.media(store_id, identifiers["media"])
        products = await self.repo.products(store_id, identifiers["product"])
        categories = await self.repo.categories(store_id, identifiers["category"])
        collections = await self.repo.collections(store_id, identifiers["collection"])
        available = {
            "media": set(media),
            "product": set(products),
            "category": set(categories),
            "collection": set(collections),
        }
        if any(
            reference.target_id not in available[reference.target_type] for reference in references
        ):
            raise StorefrontConfigurationValidationError(
                "A referenced storefront resource is unavailable"
            )
        return media, products, categories, collections

    async def validate(
        self, context: StoreAccessContext, expected_version: int
    ) -> StorefrontValidationResponse:
        context.require(Permission.PRODUCT_READ)
        configuration, document, _ = await self._load(context)
        version = 0 if configuration is None else configuration.version
        if version != expected_version:
            raise StorefrontConfigurationConflictError
        await self._authoritative_resources(context.store_id, document)
        return StorefrontValidationResponse(version=version, warnings=[])

    async def replace_section(
        self,
        context: StoreAccessContext,
        *,
        expected_version: int,
        section: str,
        value: object,
    ) -> StorefrontDocumentResponse:
        context.require(Permission.STOREFRONT_MANAGE)
        configuration, current, _ = await self._load(context, lock=True)
        version = 0 if configuration is None else configuration.version
        if version != expected_version:
            raise StorefrontConfigurationConflictError
        updated = current.model_copy(update={section: value})
        updated = StorefrontDraftDocument.model_validate(updated.model_dump())
        if updated == current:
            return StorefrontDocumentResponse(
                version=version,
                published_at=None if configuration is None else configuration.published_at,
                document=current,
            )
        await self._authoritative_resources(context.store_id, updated)
        revision = StorefrontConfigurationRevision(
            store_id=context.store_id,
            revision_number=version + 1,
            branding=updated.branding.model_dump(mode="json"),
            theme=updated.theme.model_dump(mode="json"),
            navigation=updated.navigation.model_dump(mode="json"),
            homepage=[section.model_dump(mode="json") for section in updated.homepage.sections],
            created_by_user_id=context.principal_user_id,
        )
        self.repo.add(revision)
        await self._flush()
        reference_rows = []
        for reference in document_references(updated):
            values: dict[str, object] = {
                "store_id": context.store_id,
                "revision_id": revision.id,
                "reference_path": reference.path,
                "target_type": reference.target_type,
                "media_asset_id": None,
                "product_id": None,
                "category_id": None,
                "collection_id": None,
            }
            values[
                f"{reference.target_type}_id"
                if reference.target_type != "media"
                else "media_asset_id"
            ] = reference.target_id
            reference_rows.append(StorefrontRevisionReference(**values))
        self.repo.add_all(reference_rows)
        timestamp = _now()
        if configuration is None:
            configuration = StorefrontConfiguration(
                store_id=context.store_id,
                draft_revision_id=revision.id,
            )
            self.repo.add(configuration)
        else:
            configuration.draft_revision_id = revision.id
            configuration.version += 1
            configuration.updated_at = timestamp
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action=f"storefront.{section}.updated",
            subject_type="storefront_configuration_revision",
            subject_id=revision.id,
        )
        return StorefrontDocumentResponse(
            version=configuration.version,
            published_at=configuration.published_at,
            document=updated,
        )

    async def publish(
        self, context: StoreAccessContext, expected_version: int
    ) -> StorefrontDocumentResponse:
        context.require(Permission.STOREFRONT_MANAGE)
        configuration, document, _ = await self._load(context, lock=True)
        if configuration is None or configuration.version != expected_version:
            raise StorefrontConfigurationConflictError
        await self._authoritative_resources(context.store_id, document)
        if configuration.published_revision_id == configuration.draft_revision_id:
            return StorefrontDocumentResponse(
                version=configuration.version,
                published_at=configuration.published_at,
                document=document,
            )
        timestamp = _now()
        configuration.published_revision_id = configuration.draft_revision_id
        configuration.published_at = timestamp
        configuration.published_by_user_id = context.principal_user_id
        configuration.version += 1
        configuration.updated_at = timestamp
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="storefront.published",
            subject_type="storefront_configuration_revision",
            subject_id=configuration.published_revision_id,
        )
        return StorefrontDocumentResponse(
            version=configuration.version,
            published_at=configuration.published_at,
            document=document,
        )

    async def published(self, context: StoreAccessContext) -> StorefrontDocumentResponse:
        context.require(Permission.PRODUCT_READ)
        configuration = await self.repo.configuration(context.store_id)
        if configuration is None or configuration.published_revision_id is None:
            raise StorefrontConfigurationNotFoundError
        revision = await self.repo.revision(context.store_id, configuration.published_revision_id)
        if revision is None:
            raise StorefrontConfigurationNotFoundError
        return StorefrontDocumentResponse(
            version=configuration.version,
            published_at=configuration.published_at,
            document=_document_from_revision(revision),
        )

    async def preview(
        self, context: StoreAccessContext, expected_version: int
    ) -> PublicStorefrontPresentation:
        context.require(Permission.PRODUCT_READ)
        configuration, document, _ = await self._load(context)
        version = 0 if configuration is None else configuration.version
        if version != expected_version:
            raise StorefrontConfigurationConflictError
        return await self.public_projection(context.store_id, document)

    async def public_projection(
        self, store_id: UUID, document: StorefrontDraftDocument
    ) -> PublicStorefrontPresentation:
        media, products, categories, collections = await self._authoritative_resources(
            store_id, document
        )

        def asset(identifier: UUID | None) -> PublicBrandAsset | None:
            if identifier is None:
                return None
            row = media[identifier]
            assert row.mime_type is not None and row.width is not None and row.height is not None
            return PublicBrandAsset(
                url=f"/api/v1/storefront/media/{row.id}",
                mime_type=row.mime_type,  # type: ignore[arg-type]
                width=row.width,
                height=row.height,
            )

        def public_link(link: StorefrontLink) -> tuple[str, bool]:
            if link.kind == "external":
                assert link.url is not None
                return link.url, True
            destination = link.destination
            if destination == "home":
                return "/", False
            if destination == "products":
                return "/products", False
            if destination == "search":
                suffix = "" if link.query is None else f"?q={quote(link.query)}"
                return f"/search{suffix}", False
            assert link.target_id is not None
            if destination == "product":
                slug = products[link.target_id].slug
            elif destination == "category":
                slug = categories[link.target_id].slug
            else:
                slug = collections[link.target_id].slug
            return f"/{destination}s/{slug}", False

        def navigation_item(item: NavigationItem) -> PublicNavigationItem:
            href, external = public_link(item.link)
            return PublicNavigationItem(
                label=item.label,
                href=href,
                external=external,
                children=enabled_navigation(item.children),
            )

        def enabled_navigation(items: list[NavigationItem]) -> list[PublicNavigationItem]:
            return [navigation_item(item) for item in items if item.enabled]

        homepage: list[PublicHomepageSection] = []
        for section in document.homepage.sections:
            if not section.enabled:
                continue
            content = section.model_dump(mode="json", exclude={"type", "key", "enabled"})
            if "media_asset_id" in content:
                identifier = getattr(section, "media_asset_id", None)
                public_asset = asset(identifier)
                content["media"] = (
                    None if public_asset is None else public_asset.model_dump(mode="json")
                )
                del content["media_asset_id"]
            for field, output, rows in (
                ("product_ids", "product_slugs", products),
                ("category_ids", "category_slugs", categories),
                ("collection_ids", "collection_slugs", collections),
            ):
                if field in content:
                    content[output] = [rows[item].slug for item in getattr(section, field)]
                    del content[field]
            for field in ("link", "call_to_action_link"):
                link = getattr(section, field, None)
                if field in content:
                    if link is None:
                        content[field] = None
                    else:
                        href, external = public_link(link)
                        content[field] = {"href": href, "external": external}
            homepage.append(
                PublicHomepageSection(type=section.type, key=section.key, content=content)
            )
        branding = document.branding
        return PublicStorefrontPresentation(
            branding=PublicBranding(
                display_name=branding.display_name,
                tagline=branding.tagline,
                announcement_text=branding.announcement_text,
                announcement_enabled=branding.announcement_enabled,
                logo=asset(branding.logo_asset_id),
                favicon=asset(branding.favicon_asset_id),
                social_image=asset(branding.social_image_asset_id),
                support_email=branding.support_email,
                support_phone=branding.support_phone,
                social_links=branding.social_links,
            ),
            theme=document.theme,
            navigation=PublicNavigation(
                header=enabled_navigation(document.navigation.header),
                footer=enabled_navigation(document.navigation.footer),
            ),
            homepage=homepage,
        )
