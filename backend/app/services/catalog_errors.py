class CatalogError(Exception):
    pass


class CatalogNotFoundError(CatalogError):
    pass


class CatalogConflictError(CatalogError):
    pass


class CatalogValidationError(CatalogError):
    pass


class ProductActivationUnavailableError(CatalogValidationError):
    pass
