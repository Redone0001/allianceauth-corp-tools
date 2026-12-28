import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { jsonResponse, stubFetch } from "../../api/fetchStub";
import type { Dashboard } from "../../api/industry";
import { createQueryClient } from "../../queryClient";
import IndustryDashboard from "./Industry";

const counts = { jobs: 1, runs: 5, successful_runs: 0, reporting_jobs: 1, estimated_jobs: 0 };
const start = "2026-03-30T09:00:00Z";
const end = "2026-03-31T12:45:00Z";
const data: Dashboard = {
  as_of: "2026-04-01T04:30:00Z",
  since: "2026-03-03",
  characters: { visible: 2, checked: 1, oldest: end, latest: end },
  corporations: null,
  totals: counts,
  monthly: false,
  fees: { recorded_jobs: 0, recorded_cost: null, planner: null },
  page: 1,
  page_size: 25,
  group_counts: {
    activity_id: 1,
    product_type_id: 1,
    blueprint_type_id: 1,
    installer_id: 1,
    system_id: 1,
    facility_id: 1,
    state: 1,
    source: 1,
    corporation_id: 1,
  },
  group_size: 25,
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
      names: {
        activity_id: "Invention",
        product_type_id: "Unknown product",
        blueprint_type_id: "Local blueprint",
        installer_id: "Test Pilot",
        system_id: "Unknown system",
        facility_id: "Unknown facility #90001",
        state: "Delivered",
        source: "Character",
        corporation_id: "No visible corporation record",
      },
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
  const { fetchMock, lastUrl, lastRequest } = stubFetch();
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
    fetchMock.mockResolvedValueOnce(jsonResponse({ ...data, monthly: true }));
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
    expect(await screen.findByText("Monthly activity")).toBeVisible();
    await user.click(screen.getByRole("button", { name: /Remove Installer/ }));
    expect(lastUrl().searchParams.has("installer_id")).toBe(false);
  });

  it("shows owner tax, the fee split and coverage for the active filters", async () => {
    const estimate = { installation: "119", owner_tax: "19", ccp_fees: "100" };
    const user = show({
      ...data,
      totals: { ...counts, jobs: 2 },
      fees: {
        recorded_cost: "9300000000000000.25",
        recorded_jobs: 1,
        planner: {
          estimate,
          estimated_jobs: 1,
          alpha_tax_rate: 0,
          unavailable: { "Unsupported activity": 1 },
        },
      },
      breakdowns: {
        ...data.breakdowns,
        facility_id: [
          { ...counts, key: 90001, name: "Factory", estimated_jobs: 1, owner_tax: "19" },
        ],
      },
      jobs: [{ ...data.jobs[0], estimate, recorded_cost: "0.00" }],
    });
    const fees = within(await screen.findByRole("region", { name: "Installation costs" }));
    expect(fees.getByText("19 ISK")).toBeVisible();
    expect(fees.getByText("100 ISK")).toBeVisible();
    expect(fees.getByText("119 ISK")).toBeVisible();
    expect(fees.getByText("9,300,000,000,000,000.25 ISK")).toBeVisible();
    await user.click(fees.getByText(/Current rates only/));
    expect(fees.getByText(/Unsupported activity/)).toBeVisible();
    await user.click(fees.getByRole("button", { name: "Owner tax by facility" }));
    expect(screen.getByText(/Owner tax 19 ISK/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: /Invention.*12345/ }));
    expect(screen.getByText("0 ISK")).toBeVisible();
    expect(screen.getAllByText("19 ISK")).toHaveLength(2);
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        ...data,
        fees: {
          recorded_cost: "42.00",
          recorded_jobs: 1,
          planner: null,
        },
      }),
    );
    await user.click(screen.getByRole("button", { name: /Factory/ }));
    expect(await screen.findByText("42 ISK")).toBeVisible();
    expect(lastUrl().searchParams.get("facility_id")).toBe("90001");
    expect(screen.queryByText("Estimated owner tax")).not.toBeInTheDocument();
  });

  it("uses installation dates for a custom period and clears them for rolling periods", async () => {
    const user = show();
    const period = await screen.findByRole("combobox", { name: "Period" });
    await user.selectOptions(period, "since");
    fireEvent.change(screen.getByLabelText("Installed since (UTC)"), {
      target: { value: "2025-03-16" },
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "Apply" }));
    await screen.findByText(/Installed in this period/);
    expect(lastUrl().searchParams.get("installed_since")).toBe("2025-03-16");
    expect(lastUrl().searchParams.has("days")).toBe(false);
    await user.selectOptions(period, "7");
    await screen.findByText(/Includes earlier open jobs/);
    expect(lastUrl().searchParams.has("installed_since")).toBe(false);
    expect(lastUrl().searchParams.get("days")).toBe("7");
  });

  it("combines selected facilities in a single request and keeps the remaining filter on removal", async () => {
    const user = show({
      ...data,
      fees: {
        recorded_cost: null,
        recorded_jobs: 0,
        planner: { estimate: null, estimated_jobs: 0, alpha_tax_rate: 0, unavailable: {} },
      },
      group_counts: { ...data.group_counts, facility_id: 3 },
      breakdowns: {
        ...data.breakdowns,
        facility_id: ["Factory", "Refinery", "Shipyard"].map((name, i) => ({
          ...counts,
          key: 90001 + i,
          name,
        })),
      },
    });
    await user.click(await screen.findByRole("button", { name: "Owner tax by facility" }));
    await user.click(screen.getByRole("checkbox", { name: "Include Factory" }));
    await user.click(screen.getByRole("checkbox", { name: "Include Shipyard" }));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "Filter to selection (2)" }));
    const remove = await screen.findByRole("button", { name: /Remove Facility.*Factory/ });
    expect(lastUrl().searchParams.getAll("facility_ids")).toEqual(["90001", "90003"]);
    expect(lastUrl().searchParams.has("facility_id")).toBe(false);
    await user.click(remove);
    await waitFor(() => expect(lastUrl().searchParams.get("facility_id")).toBe("90003"));
    expect(lastUrl().searchParams.has("facility_ids")).toBe(false);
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

  it("lets a member switch periods immediately and recovers from a gateway timeout", async () => {
    const user = show();
    await screen.findByText("Local blueprint");
    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: "Timeout" }, 504));
    await user.selectOptions(screen.getByRole("combobox", { name: "Period" }), "365");
    await user.click(await screen.findByRole("button", { name: "Try 7 days" }));
    expect(await screen.findByText("Local blueprint")).toBeVisible();
    expect(lastUrl().searchParams.get("days")).toBe("7");
    expect(lastRequest().headers.get("X-Industry-Reuse")).toBe("1");
    await user.click(screen.getByRole("button", { name: "Reload" }));
    expect(lastRequest().headers.get("X-Industry-Reuse")).toBeNull();
  });

  it("keeps a busy search local and does not retry busy dashboard requests", async () => {
    const user = show({ ...data, group_counts: { ...data.group_counts, installer_id: 10000 } });
    const input = await screen.findByRole("combobox", { name: "Filter jobs" });
    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: "Busy" }, 503));
    await user.type(input, "unlisted");
    expect(await screen.findByText(/Filter search is busy/)).toBeVisible();
    expect(screen.getByText("Local blueprint")).toBeVisible();
    await user.keyboard("{Escape}");
    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: "Busy" }, 503));
    await user.selectOptions(screen.getByRole("combobox", { name: "Period" }), "90");
    expect(await screen.findByText(/Industry data is busy/)).toBeVisible();
    expect(fetchMock).toHaveBeenCalledTimes(3);
    await user.click(screen.getByRole("button", { name: "Try 7 days" }));
    expect(await screen.findByText("Local blueprint")).toBeVisible();
  });

  it("pages a large breakdown and searches beyond the current page", async () => {
    const user = show({ ...data, group_counts: { ...data.group_counts, installer_id: 10000 } });
    await user.selectOptions(
      await screen.findByRole("combobox", { name: "Group by" }),
      "installer_id",
    );
    await user.click(screen.getByRole("button", { name: "Next groups" }));
    expect(lastUrl().searchParams.get("group_by")).toBe("installer_id");
    expect(lastUrl().searchParams.get("group_page")).toBe("2");
    expect(screen.getByText("2 / 400")).toBeVisible();
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        ...data,
        breakdowns: {
          ...data.breakdowns,
          installer_id: [{ ...counts, key: 19991, name: "Other Installer" }],
        },
      }),
    );
    await user.type(screen.getByRole("combobox", { name: "Filter jobs" }), "Other Installer");
    const option = await screen.findByRole("option", { name: /Other Installer/ });
    expect(lastUrl().searchParams.get("search")).toBe("other installer");
    await user.click(option);
    expect(lastUrl().searchParams.get("installer_id")).toBe("19991");
    expect(lastUrl().searchParams.has("group_page")).toBe(false);
  });
});
