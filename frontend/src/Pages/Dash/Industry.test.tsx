import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { jsonResponse, stubFetch } from "../../api/fetchStub";
import type { Dashboard } from "../../api/industry";
import { createQueryClient } from "../../queryClient";
import IndustryDashboard from "./Industry";

const counts = { jobs: 1, runs: 5, successful_runs: 0, reporting_jobs: 1 };
const start = "2026-03-30T09:00:00Z";
const end = "2026-03-31T12:45:00Z";
const data: Dashboard = {
  as_of: "2026-04-01T04:30:00Z",
  since: "2026-03-03",
  characters: { visible: 2, checked: 1, oldest: end, latest: end },
  corporations: null,
  totals: counts,
  page: 1,
  page_size: 25,
  trend: [
    { start: "2026-03-30", started: 1, delivered: 0 },
    { start: "2026-03-31", started: 0, delivered: 1 },
  ],
  breakdowns: {
    activity_id: [{ ...counts, key: 8, name: "Invention" }],
    product_type_id: [{ ...counts, key: 0, name: "Unknown product" }],
    blueprint_type_id: [{ ...counts, key: 10, name: "Local blueprint" }],
    facility_id: [{ ...counts, key: 90001, name: "Unknown facility #90001" }],
    system_id: [{ ...counts, key: 0, name: "Unknown system" }],
    installer_id: [{ ...counts, key: 42, name: "Test Pilot" }],
    corporation_id: [{ ...counts, key: 0, name: "No visible corporation record" }],
    state: [{ ...counts, key: "delivered", name: "Delivered" }],
    source: [{ ...counts, key: "character", name: "Character" }],
  },
  jobs: [
    {
      job_id: 12345,
      activity_id: 8,
      product_type_id: 0,
      blueprint_type_id: 10,
      facility_id: 90001,
      system_id: null,
      installer_id: 42,
      corporation_id: null,
      state: "delivered",
      status: "delivered",
      source: "character",
      runs: 5,
      successful_runs: 0,
      start_date: start,
      end_date: end,
      completed_date: "2026-03-31T13:15:00Z",
    },
  ],
};

describe("Industry Dashboard", () => {
  const { fetchMock, lastUrl } = stubFetch();
  afterEach(() => fetchMock.mockReset());

  function show(payload = data) {
    fetchMock.mockImplementation(async () => jsonResponse(payload));
    render(
      <QueryClientProvider client={createQueryClient()}>
        <IndustryDashboard />
      </QueryClientProvider>,
    );
    return userEvent.setup();
  }

  it("shows stored results including zero, coverage and distinct schedule and delivery times", async () => {
    const user = show();
    const row = await screen.findByRole("row", { name: /12345/ });
    expect(lastUrl().pathname).toBe("/audit/api/dash/industry");
    expect(within(row).getByText("0")).toBeVisible();
    expect(within(row).getByText("Local blueprint")).toBeVisible();
    expect(within(row).getByText("Unknown product")).toBeVisible();
    expect(within(row).getByText("Unknown facility #90001")).toBeVisible();
    expect(within(row).getByText("2026-03-31 13:15")).toBeVisible();
    await user.click(within(row).getByRole("button"));
    expect(screen.getByText("2026-03-31 12:45")).toBeVisible();
    expect(screen.getByText("Character")).toBeVisible();
    await user.click(screen.getByText("Data coverage"));
    expect(screen.getByText(/1 of 2 visible audits/)).toBeVisible();
    expect(screen.queryByText("Corporations")).not.toBeInTheDocument();
  });

  it("combines status, breakdown and searchable filters and resets pagination on change", async () => {
    const user = show({ ...data, totals: { ...counts, jobs: 26 } });
    await user.click(await screen.findByRole("button", { name: "Next" }));
    expect(lastUrl().searchParams.get("page")).toBe("2");
    await user.click(screen.getByRole("button", { name: /Delivered/ }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Group by" }), "system_id");
    await user.click(screen.getByRole("button", { name: "Unknown system" }));
    await user.type(screen.getByRole("combobox", { name: "Filter jobs" }), "Pilot");
    await user.click(screen.getByRole("option", { name: /Test Pilot/ }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Period" }), "365");
    await waitFor(() =>
      expect(Object.fromEntries(lastUrl().searchParams)).toEqual({
        page: "1",
        days: "365",
        system_id: "0",
        state: "delivered",
        installer_id: "42",
      }),
    );
    expect(screen.getByText("Monthly activity")).toBeVisible();
    await user.click(screen.getByRole("button", { name: /Remove Installer/ }));
    expect(lastUrl().searchParams.has("installer_id")).toBe(false);
  });

  it("keeps the coverage explanation visible when there are no jobs", async () => {
    show({
      ...data,
      jobs: [],
      totals: { jobs: 0, runs: 0, successful_runs: null, reporting_jobs: 0 },
    });
    expect(await screen.findByText("No matching industry jobs")).toBeVisible();
    expect(screen.getByText("No reported results")).toBeVisible();
    expect(screen.getByText("Data coverage")).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});
