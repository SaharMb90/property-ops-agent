export type Me = { id: string; role: string; properties: string[]; tools: string[]; planner: string };
export type Kpi = {
  property_id: string; property: string; city: string; units: number; occupied: number;
  occupancy_pct: number; billed: number; collected: number; collection_pct: number;
};
export type Kpis = { month: string; properties: Kpi[]; total: Omit<Kpi, "property_id" | "property" | "city"> };
export type Trend = { property: string; points: { month: string; occupancy_pct: number }[] };
export type Step = { tool: string; args: Record<string, unknown>; outcome: "ok" | "denied" | "invalid" };
export type Answer = { answer: string; status: string; planner: string; trace: Step[]; ms: number };
export type Approval = {
  id: string; status: "pending" | "approved" | "rejected"; lease_id: string; to: string; subject: string; body: string;
};

export async function api<T>(token: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: body ? "POST" : "GET",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? `Request failed (${res.status})`);
  return res.json();
}
