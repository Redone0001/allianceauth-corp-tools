import { getCatApi, unwrap } from "./Api";
import type { components, paths } from "./CtApi";

export type Dashboard = components["schemas"]["IndustryDashboard"];
export type Dimension = keyof Dashboard["breakdowns"];
export type Group = components["schemas"]["IndustryGroup"];
export type IndustryFilters = NonNullable<
  paths["/audit/api/dash/industry"]["get"]["parameters"]["query"]
>;

export function loadIndustry(filters: IndustryFilters, signal?: AbortSignal, reuse = true) {
  return unwrap(
    getCatApi().GET("/audit/api/dash/industry", {
      params: { query: filters },
      signal,
      headers: reuse ? { "X-Industry-Reuse": "1" } : {},
    }),
  );
}
