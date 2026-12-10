import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/Api";
import { getFitCheck } from "../../api/character";
import CharacterFitCheck from "./FitCheck";

vi.mock("../../api/character", () => ({ getFitCheck: vi.fn() }));

const fit = "[Rifter, Test]";
const api = vi.mocked(getFitCheck);

function renderPage() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={["/123"]}>
        <Routes>
          <Route path="/:characterID" element={<CharacterFitCheck />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Fit Check", () => {
  beforeEach(() => {
    api.mockReset();
  });

  it("shows loading only while checking a submitted fit, then displays the results", async () => {
    const user = userEvent.setup();
    type FitResult = Awaited<ReturnType<typeof getFitCheck>>;
    let finish!: (result: FitResult) => void;
    api.mockReturnValue(new Promise((resolve) => {
      finish = resolve;
    }));
    renderPage();

    const check = screen.getByRole("button", { name: "Check" });
    expect(check).toBeDisabled();
    expect(screen.queryByText("Checking EFT")).not.toBeInTheDocument();
    expect(api).not.toHaveBeenCalled();

    await user.click(screen.getByRole("textbox", { name: "Fitting to Check" }));
    await user.paste(fit);
    expect(screen.queryByText("Checking EFT")).not.toBeInTheDocument();
    await user.click(check);
    expect(await screen.findByText("Checking EFT")).toBeInTheDocument();
    expect(api).toHaveBeenCalledWith(fit, 123);

    finish({ skills: [{ s: 3329, n: "Minmatar Frigate", l: 3 }], chars: {} });
    expect(await screen.findByText("Minmatar Frigate")).toBeInTheDocument();
    expect(screen.getByText("No character skill data available.")).toBeInTheDocument();
    expect(screen.queryByText("Checking EFT")).not.toBeInTheDocument();
  });

  it("shows the request error and allows another check", async () => {
    const user = userEvent.setup();
    api.mockRejectedValueOnce(new ApiError(new Response(null, { status: 403 }), "Permission Denied"));
    api.mockResolvedValueOnce({ skills: [], chars: {} });
    renderPage();

    await user.click(screen.getByRole("textbox", { name: "Fitting to Check" }));
    await user.paste(fit);
    const check = screen.getByRole("button", { name: "Check" });
    await user.click(check);
    expect(await screen.findByText("Permission Denied")).toBeInTheDocument();
    await user.click(check);
    expect(await screen.findByText("No skill requirements found for this fitting.")).toBeInTheDocument();
  });
});
