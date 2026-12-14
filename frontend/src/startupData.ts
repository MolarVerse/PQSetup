type StartupKey = "bootstrap";

declare global {
  interface Window {
    __pqsetupStartup?: Partial<Record<StartupKey, Promise<Response>>>;
  }
}

export function takeStartupResponse(
  key: StartupKey,
): Promise<Response | null> | null {
  const requests =
    typeof window === "undefined" ? undefined : window.__pqsetupStartup;
  const request = requests?.[key];
  if (!requests || !request) return null;
  delete requests[key];
  return request.then(
    (response) => (response.ok ? response : null),
    () => null,
  );
}
