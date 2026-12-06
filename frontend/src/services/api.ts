import axios from "axios";

declare global {
  interface Window {
    DROP_VIEWER_BACKEND_URL: string;
  }
}

export const api = axios.create({
  baseURL: `${window.DROP_VIEWER_BACKEND_URL.replace(/\/$/, "")}/v1`,
  timeout: 60000,
  headers: { Accept: "application/json" },
});

export function errorMessage(error: unknown): string {
  if (axios.isAxiosError<{ error?: string; detail?: string }>(error)) {
    if (error.code === "ECONNABORTED") return "The API timed out. Please try again.";
    if (!error.response) return "Cannot reach the API. Check the backend connection.";
    if (error.response.status >= 500) return "The API is temporarily unavailable. Please retry.";
    return error.response.data?.error || `Request failed (${error.response.status}).`;
  }
  return error instanceof Error ? error.message : "An unexpected error occurred.";
}
