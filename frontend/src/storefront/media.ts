const PUBLIC_MEDIA =
  /^\/api\/v1\/storefront\/media\/([0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})$/i;
const DEMO_MEDIA = /^\/demo\/[a-z0-9-]+\.svg$/;

export function storefrontMediaSource(url: string): string | null {
  const match = PUBLIC_MEDIA.exec(url);
  if (match) return `/media/${encodeURIComponent(match[1])}`;
  if (process.env.NODE_ENV !== "production" && DEMO_MEDIA.test(url)) return url;
  return null;
}
