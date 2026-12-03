const env = import.meta.env as Record<string, string | undefined>;

export const apiBaseUrl = (env.VITE_API_BASE_URL ?? "http://localhost:8000/api/v1").replace(/\/$/, "");
export const webSocketBaseUrl =
  env.VITE_WS_BASE_URL ?? "ws://localhost:8000/api/v1/ws";
