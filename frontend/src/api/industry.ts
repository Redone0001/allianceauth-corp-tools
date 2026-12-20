import { getCatApi, unwrap } from "./Api";
import type { components } from "./CtApi";

export type Dashboard = components["schemas"]["IndustryDashboard"];
export type Dimension = keyof Dashboard["breakdowns"];
export type Group = components["schemas"]["IndustryGroup"];
export type IndustryFilters = components["schemas"]["IndustryFilters"];

export function loadIndustry(filters: IndustryFilters, signal?: AbortSignal) {
  return unwrap(
    getCatApi().GET("/audit/api/dash/industry", { params: { query: filters }, signal }),
  );
}
