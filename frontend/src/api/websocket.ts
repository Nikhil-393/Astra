import { webSocketBaseUrl } from "./config";
import { apiTokenFor } from "./client";
import type { ApiEventEnvelope } from "../types/mission";

export function connectToRun(
  runId: string,
  afterSequence: number,
  onEvent: (event: ApiEventEnvelope) => void,
  onError?: (event: Event | Error) => void,
  onClose?: (event: CloseEvent) => void,
  accessToken?: string,
): WebSocket {
  const url = new URL(webSocketBaseUrl);
  url.searchParams.set("run_id", runId);
  url.searchParams.set("after_sequence", String(afterSequence));
  const token = accessToken ?? apiTokenFor("researcher");
  const socket = token
    ? new WebSocket(url, ["astra-x-auth", token])
    : new WebSocket(url);
  socket.addEventListener("message", (message: MessageEvent<string>) => {
    try {
      onEvent(JSON.parse(message.data) as ApiEventEnvelope);
    } catch (error) {
      onError?.(error instanceof Error ? error : new Error("Invalid WebSocket event payload."));
    }
  });
  if (onError) socket.addEventListener("error", onError);
  if (onClose) socket.addEventListener("close", onClose);
  return socket;
}
