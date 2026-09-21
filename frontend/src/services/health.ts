const DEFAULT_API_BASE_URL = "http://localhost:8000";

export interface HealthResponse {
  service: string;
  status: "ok";
}

export async function getApiHealth(
  request: typeof fetch = fetch,
): Promise<HealthResponse> {
  const apiBaseUrl = process.env.API_BASE_URL ?? DEFAULT_API_BASE_URL;
  const response = await request(`${apiBaseUrl}/api/v1/health`, {
    cache: "no-store",
    headers: { Accept: "application/json" },
  });

  if (!response.ok) {
    throw new Error(`API health check failed with status ${response.status}`);
  }

  return (await response.json()) as HealthResponse;
}
