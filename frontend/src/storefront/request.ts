import "server-only";

import { cache } from "react";
import { headers } from "next/headers";
import { notFound } from "next/navigation";

import {
  getStorefrontClient,
  normalizeRequestHostname,
} from "@/storefront/client";
import { StorefrontNotFoundError } from "@/storefront/errors";
import { selectStorefrontTheme } from "@/storefront/themes";

export const getRequestHostname = cache(async (): Promise<string> => {
  return normalizeRequestHostname((await headers()).get("host"));
});

export const getStorefrontContext = cache(async () => {
  const hostname = await getRequestHostname();
  const client = getStorefrontClient(hostname);
  const configuration = await client.configuration();
  return {
    hostname,
    client,
    configuration,
    theme: selectStorefrontTheme(configuration, hostname),
  };
});

export async function requiredStorefrontResource<T>(
  operation: Promise<T>,
): Promise<T> {
  try {
    return await operation;
  } catch (error) {
    if (error instanceof StorefrontNotFoundError) notFound();
    throw error;
  }
}
