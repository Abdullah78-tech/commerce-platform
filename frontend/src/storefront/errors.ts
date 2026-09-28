export class StorefrontNotFoundError extends Error {
  constructor() {
    super("The requested storefront resource is unavailable.");
    this.name = "StorefrontNotFoundError";
  }
}

export class StorefrontServiceError extends Error {
  constructor() {
    super("The storefront service is temporarily unavailable.");
    this.name = "StorefrontServiceError";
  }
}

export class StorefrontConfigurationError extends Error {
  constructor(message = "The storefront is not safely configured.") {
    super(message);
    this.name = "StorefrontConfigurationError";
  }
}
