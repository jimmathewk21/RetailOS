export const roles = ["owner", "manager", "staff", "analyst"] as const;
export type Role = typeof roles[number];
export const roleName: Record<Role, string> = {
  owner: "Owner", manager: "Store Manager", staff: "Staff", analyst: "Analyst",
};
export type Store = { id: string; name: string; code: string; city: string; region: string; active: number | boolean };
export type User = { id: string; username: string; roles: Role[]; store_ids: string[]; enabled: boolean };
export type ReportingDates = { start: string; end: string };
export type Identity = {
  enrollment_required: boolean; workspace: "live" | "synthetic"; workspace_dates: ReportingDates | null;
  runtime: "standalone" | "master" | "store";
  store_setup: { address: string; fingerprint: string } | null;
  store_ready: boolean;
  user: (Omit<User, "enabled"> & { permissions: string[] }) | null;
};

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

export async function api<T>(path: string, method = "GET", data?: object, timeout = 8000): Promise<T> {
  const body = data instanceof Blob ? { headers: { "Content-Type": "text/csv" }, body: data }
    : data ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) } : {};
  const response = await fetch("/api" + path, {
    method, cache: "no-store", signal: AbortSignal.timeout(timeout), ...body,
  });
  if (response.status === 204) return undefined as T;
  const result = await response.json();
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/auth/")) {
      window.dispatchEvent(new Event("retailos-session-ended"));
    }
    throw new ApiError(response.status, result.error?.message || "RetailOS could not complete the request.");
  }
  return result;
}
