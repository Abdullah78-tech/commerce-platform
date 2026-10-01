"""Strict contracts for safe storefront presentation administration."""

import re
from datetime import datetime
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ThemePreset = Literal["electronics", "beauty", "furniture", "custom"]
TypographyPreset = Literal["modern", "editorial", "geometric"]
ButtonStyle = Literal["solid", "outline", "soft"]
CornerRadiusPreset = Literal["sharp", "subtle", "rounded", "pill"]
SpacingDensityPreset = Literal["compact", "comfortable", "spacious"]
ProductCardStyle = Literal["minimal", "bordered", "elevated"]
HeaderStyle = Literal["minimal", "centered", "utility"]
FooterStyle = Literal["compact", "columns", "editorial"]
InternalDestination = Literal["home", "products", "product", "category", "collection", "search"]

_HEX_COLOR = re.compile(r"^#[0-9A-F]{6}$")
_KEY = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
_PHONE = re.compile(r"^\+[1-9][0-9]{7,14}$")
_ENCODED_URL_CONTROL_OR_BACKSLASH = re.compile(r"%(?:0[0-9a-f]|1[0-9a-f]|5c|7f)", re.I)


class StrictStorefrontModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def _trimmed(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        raise ValueError("Text cannot be blank")
    return normalized


def validate_https_url(value: str) -> str:
    if (
        value != value.strip()
        or any(
            character.isspace() or ord(character) < 32 or ord(character) == 127
            for character in value
        )
        or "\\" in value
        or _ENCODED_URL_CONTROL_OR_BACKSLASH.search(value) is not None
    ):
        raise ValueError("External URLs contain unsafe characters")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as error:
        raise ValueError("External URL is malformed") from error
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or port not in {None, 443}
    ):
        raise ValueError("External URLs must be credential-free HTTPS URLs")
    return value


def _linear_channel(value: int) -> float:
    channel = value / 255
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4


def contrast_ratio(first: str, second: str) -> float:
    def luminance(color: str) -> float:
        channels = [int(color[index : index + 2], 16) for index in (1, 3, 5)]
        red, green, blue = (_linear_channel(channel) for channel in channels)
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    brighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (brighter + 0.05) / (darker + 0.05)


class SocialLink(StrictStorefrontModel):
    platform: Literal["facebook", "instagram", "linkedin", "pinterest", "tiktok", "x", "youtube"]
    url: str = Field(min_length=9, max_length=500)

    @field_validator("url")
    @classmethod
    def safe_url(cls, value: str) -> str:
        return validate_https_url(value)


class BrandingConfiguration(StrictStorefrontModel):
    display_name: str = Field(min_length=1, max_length=200)
    tagline: str | None = Field(default=None, max_length=240)
    announcement_text: str | None = Field(default=None, max_length=300)
    announcement_enabled: bool = False
    logo_asset_id: UUID | None = None
    favicon_asset_id: UUID | None = None
    social_image_asset_id: UUID | None = None
    support_email: str | None = Field(default=None, max_length=254)
    support_phone: str | None = Field(default=None, max_length=16)
    social_links: list[SocialLink] = Field(default_factory=list, max_length=10)

    @field_validator("display_name", "tagline", "announcement_text")
    @classmethod
    def trim_text(cls, value: str | None) -> str | None:
        return _trimmed(value)

    @field_validator("support_email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().casefold()
        if _EMAIL.fullmatch(normalized) is None:
            raise ValueError("Support email is invalid")
        return normalized

    @field_validator("support_phone")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if _PHONE.fullmatch(value) is None:
            raise ValueError("Support phone must use E.164 format")
        return value

    @model_validator(mode="after")
    def validate_announcement_and_socials(self) -> Self:
        if self.announcement_enabled and self.announcement_text is None:
            raise ValueError("Enabled announcements require text")
        platforms = [link.platform for link in self.social_links]
        if len(platforms) != len(set(platforms)):
            raise ValueError("Social platforms must be unique")
        return self


class ThemePalette(StrictStorefrontModel):
    background: str
    surface: str
    text: str
    muted_text: str
    primary: str
    primary_text: str
    border: str

    @field_validator("*")
    @classmethod
    def normalized_color(cls, value: str) -> str:
        normalized = value.upper()
        if _HEX_COLOR.fullmatch(normalized) is None:
            raise ValueError("Colors must use six-digit hexadecimal notation")
        return normalized

    @model_validator(mode="after")
    def validate_contrast(self) -> Self:
        for foreground, background, label in (
            (self.text, self.background, "text/background"),
            (self.text, self.surface, "text/surface"),
            (self.muted_text, self.background, "muted text/background"),
            (self.primary_text, self.primary, "primary control"),
        ):
            if contrast_ratio(foreground, background) < 4.5:
                raise ValueError(f"Insufficient color contrast for {label}")
        return self


class ThemeConfiguration(StrictStorefrontModel):
    preset: ThemePreset
    palette: ThemePalette
    typography: TypographyPreset
    button_style: ButtonStyle
    corner_radius: CornerRadiusPreset
    spacing_density: SpacingDensityPreset
    product_card_style: ProductCardStyle
    header_style: HeaderStyle
    footer_style: FooterStyle


class StorefrontLink(StrictStorefrontModel):
    kind: Literal["internal", "external"]
    destination: InternalDestination | None = None
    target_id: UUID | None = None
    query: str | None = Field(default=None, max_length=100)
    url: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_shape(self) -> Self:
        if self.kind == "external":
            if (
                any(value is not None for value in (self.destination, self.target_id, self.query))
                or self.url is None
            ):
                raise ValueError("External link shape is invalid")
            self.url = validate_https_url(self.url)
            return self
        if self.url is not None or self.destination is None:
            raise ValueError("Internal link shape is invalid")
        requires_target = self.destination in {"product", "category", "collection"}
        if requires_target != (self.target_id is not None):
            raise ValueError("Internal resource link target is invalid")
        if self.destination != "search" and self.query is not None:
            raise ValueError("Only search links may define a query")
        if self.destination == "search" and self.query is not None:
            self.query = _trimmed(self.query)
        return self


class NavigationItem(StrictStorefrontModel):
    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    link: StorefrontLink
    children: list["NavigationItem"] = Field(default_factory=list, max_length=10)

    @field_validator("key")
    @classmethod
    def validate_key(cls, value: str) -> str:
        if _KEY.fullmatch(value) is None:
            raise ValueError("Navigation keys must be normalized identifiers")
        return value

    @field_validator("label")
    @classmethod
    def trim_label(cls, value: str) -> str:
        return _trimmed(value) or ""


class NavigationConfiguration(StrictStorefrontModel):
    header: list[NavigationItem] = Field(default_factory=list, max_length=20)
    footer: list[NavigationItem] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_tree(self) -> Self:
        keys: list[str] = []

        def visit(items: list[NavigationItem], depth: int) -> None:
            if items and depth > 2:
                raise ValueError("Navigation nesting exceeds two levels")
            for item in items:
                keys.append(item.key)
                visit(item.children, depth + 1)

        visit(self.header, 1)
        visit(self.footer, 1)
        if len(keys) > 100 or len(keys) != len(set(keys)):
            raise ValueError("Navigation keys must be unique and bounded")
        return self


class SectionBase(StrictStorefrontModel):
    key: str = Field(min_length=1, max_length=64)
    enabled: bool = True

    @field_validator("key")
    @classmethod
    def validate_key(cls, value: str) -> str:
        if _KEY.fullmatch(value) is None:
            raise ValueError("Section keys must be normalized identifiers")
        return value


class HeroSection(SectionBase):
    type: Literal["hero"]
    title: str = Field(min_length=1, max_length=160)
    body: str | None = Field(default=None, max_length=500)
    media_asset_id: UUID | None = None
    media_alt_text: str | None = Field(default=None, max_length=300)
    decorative: bool = False
    call_to_action_label: str | None = Field(default=None, max_length=80)
    call_to_action_link: StorefrontLink | None = None

    @model_validator(mode="after")
    def validate_accessibility_and_call_to_action(self) -> Self:
        self.media_alt_text = _trimmed(self.media_alt_text)
        if self.media_asset_id is None:
            if self.media_alt_text is not None or self.decorative:
                raise ValueError("Hero media accessibility requires configured media")
        elif self.decorative == (self.media_alt_text is not None):
            raise ValueError("Hero media requires alt text or explicit decorative treatment")
        if (self.call_to_action_label is None) != (self.call_to_action_link is None):
            raise ValueError("Hero call-to-action label and link must be provided together")
        return self


class AnnouncementSection(SectionBase):
    type: Literal["announcement"]
    text: str = Field(min_length=1, max_length=300)
    link: StorefrontLink | None = None


class FeaturedProductsSection(SectionBase):
    type: Literal["featured_products"]
    title: str = Field(min_length=1, max_length=120)
    product_ids: list[UUID] = Field(min_length=1, max_length=12)


class FeaturedCategoriesSection(SectionBase):
    type: Literal["featured_categories"]
    title: str = Field(min_length=1, max_length=120)
    category_ids: list[UUID] = Field(min_length=1, max_length=12)


class FeaturedCollectionsSection(SectionBase):
    type: Literal["featured_collections"]
    title: str = Field(min_length=1, max_length=120)
    collection_ids: list[UUID] = Field(min_length=1, max_length=12)


class ImageWithTextSection(SectionBase):
    type: Literal["image_with_text"]
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=1000)
    media_asset_id: UUID
    media_alt_text: str = Field(min_length=1, max_length=300)
    image_position: Literal["start", "end"] = "start"
    link_label: str | None = Field(default=None, max_length=80)
    link: StorefrontLink | None = None

    @model_validator(mode="after")
    def validate_link(self) -> Self:
        self.media_alt_text = _trimmed(self.media_alt_text) or ""
        if (self.link_label is None) != (self.link is None):
            raise ValueError("Image-with-text link label and target must be provided together")
        return self


class TrustFeature(StrictStorefrontModel):
    icon: Literal["delivery", "quality", "returns", "secure", "support", "warranty"]
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=200)


class TrustFeaturesSection(SectionBase):
    type: Literal["trust_features"]
    title: str | None = Field(default=None, max_length=120)
    features: list[TrustFeature] = Field(min_length=1, max_length=6)


class NewsletterSection(SectionBase):
    type: Literal["newsletter"]
    title: str = Field(min_length=1, max_length=120)
    body: str | None = Field(default=None, max_length=300)


HomepageSection = Annotated[
    HeroSection
    | AnnouncementSection
    | FeaturedProductsSection
    | FeaturedCategoriesSection
    | FeaturedCollectionsSection
    | ImageWithTextSection
    | TrustFeaturesSection
    | NewsletterSection,
    Field(discriminator="type"),
]


class HomepageConfiguration(StrictStorefrontModel):
    sections: list[HomepageSection] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def validate_unique_sections_and_references(self) -> Self:
        keys = [section.key for section in self.sections]
        if len(keys) != len(set(keys)):
            raise ValueError("Homepage section keys must be unique")
        for section in self.sections:
            for field in ("product_ids", "category_ids", "collection_ids"):
                identifiers = getattr(section, field, [])
                if len(identifiers) != len(set(identifiers)):
                    raise ValueError("Homepage references must be unique within a section")
        return self


class StorefrontDraftDocument(StrictStorefrontModel):
    branding: BrandingConfiguration
    theme: ThemeConfiguration
    navigation: NavigationConfiguration
    homepage: HomepageConfiguration


class StorefrontVersionRequest(StrictStorefrontModel):
    expected_version: int = Field(ge=0)


class BrandingDraftUpdate(StorefrontVersionRequest):
    branding: BrandingConfiguration


class ThemeDraftUpdate(StorefrontVersionRequest):
    theme: ThemeConfiguration


class NavigationDraftUpdate(StorefrontVersionRequest):
    navigation: NavigationConfiguration


class HomepageDraftUpdate(StorefrontVersionRequest):
    homepage: HomepageConfiguration


class BrandingDraftResponse(StrictStorefrontModel):
    version: int
    branding: BrandingConfiguration


class ThemeDraftResponse(StrictStorefrontModel):
    version: int
    theme: ThemeConfiguration


class NavigationDraftResponse(StrictStorefrontModel):
    version: int
    navigation: NavigationConfiguration


class HomepageDraftResponse(StrictStorefrontModel):
    version: int
    homepage: HomepageConfiguration


class StorefrontDocumentResponse(StrictStorefrontModel):
    version: int
    published_at: datetime | None
    document: StorefrontDraftDocument


class StorefrontValidationResponse(StrictStorefrontModel):
    valid: Literal[True] = True
    version: int
    warnings: list[str]


class StorefrontEditorResource(StrictStorefrontModel):
    id: UUID
    name: str
    slug: str


class StorefrontEditorMedia(StrictStorefrontModel):
    id: UUID
    mime_type: Literal["image/jpeg", "image/png", "image/webp"]
    width: int = Field(ge=1, le=4096)
    height: int = Field(ge=1, le=4096)
    created_at: datetime


class StorefrontEditorContextResponse(StrictStorefrontModel):
    store_name: str
    authorization_scope: Literal["platform", "store"]
    role: (
        Literal[
            "store_owner",
            "store_admin",
            "product_manager",
            "order_manager",
            "inventory_manager",
            "viewer",
        ]
        | None
    )
    can_manage: bool


class StorefrontEditorMediaPage(StrictStorefrontModel):
    resource_type: Literal["media"]
    items: list[StorefrontEditorMedia] = Field(max_length=50)
    selected: list[StorefrontEditorMedia] = Field(max_length=30)
    next_cursor: str | None = Field(default=None, max_length=512)


class StorefrontEditorNamedResourcePage(StrictStorefrontModel):
    resource_type: Literal["product", "category", "collection"]
    items: list[StorefrontEditorResource] = Field(max_length=50)
    selected: list[StorefrontEditorResource] = Field(max_length=30)
    next_cursor: str | None = Field(default=None, max_length=512)


StorefrontEditorResourcePage = Annotated[
    StorefrontEditorMediaPage | StorefrontEditorNamedResourcePage,
    Field(discriminator="resource_type"),
]


class PublicBrandAsset(StrictStorefrontModel):
    url: str
    mime_type: Literal["image/jpeg", "image/png", "image/webp"]
    width: int = Field(ge=1, le=4096)
    height: int = Field(ge=1, le=4096)


class PublicBranding(StrictStorefrontModel):
    display_name: str
    tagline: str | None
    announcement_text: str | None
    announcement_enabled: bool
    logo: PublicBrandAsset | None
    favicon: PublicBrandAsset | None
    social_image: PublicBrandAsset | None
    support_email: str | None
    support_phone: str | None
    social_links: list[SocialLink]


class PublicNavigationItem(StrictStorefrontModel):
    label: str
    href: str
    external: bool
    children: list["PublicNavigationItem"]


class PublicNavigation(StrictStorefrontModel):
    header: list[PublicNavigationItem]
    footer: list[PublicNavigationItem]


class PublicHomepageSection(StrictStorefrontModel):
    type: Literal[
        "hero",
        "announcement",
        "featured_products",
        "featured_categories",
        "featured_collections",
        "image_with_text",
        "trust_features",
        "newsletter",
    ]
    key: str
    content: dict[str, object]


class PublicStorefrontPresentation(StrictStorefrontModel):
    branding: PublicBranding
    theme: ThemeConfiguration
    navigation: PublicNavigation
    homepage: list[PublicHomepageSection]
