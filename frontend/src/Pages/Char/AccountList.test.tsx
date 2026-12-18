import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { getCharacterList } from "../../api/character";
import AccountList from "./AccountList";

vi.mock("../../api/character", () => ({ getCharacterList: vi.fn() }));

describe("AccountList", () => {
  it("previews accounts with missing character ESI independently of other audit issues", async () => {
    const main = {
      character_id: 1,
      character_name: "Affected Account",
      corporation_id: 10,
      corporation_name: "Corp",
    };
    const otherMain = { ...main, character_name: "Other Account", character_id: 3 };
    vi.mocked(getCharacterList).mockResolvedValue([
      {
        main,
        orphan: false,
        pending_group_applicant: false,
        characters: [
          { character: main, active: true },
          {
            character: { ...main, character_name: "Missing Alt", character_id: 2 },
            active: false,
            unlinked: true,
          },
        ],
      },
      {
        main: otherMain,
        orphan: false,
        pending_group_applicant: true,
        characters: [{ character: otherMain, active: false }],
        biomassed_characters: [
          {
            character: { ...main, character_id: 4, character_name: "Former Alt" },
            active: false,
            biomassed: true,
          },
        ],
      },
    ]);

    const user = userEvent.setup();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <AccountList />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const filter = await screen.findByLabelText("Only accounts with missing ESI (1)");
    expect(screen.getByRole("link", { name: "Other Account" })).toBeInTheDocument();
    expect(screen.queryByText("Former Alt (Biomassed)")).not.toBeInTheDocument();
    await user.click(screen.getByLabelText("Show Biomassed Characters"));
    expect(screen.getByText("Former Alt (Biomassed)")).toBeInTheDocument();
    expect(screen.getByText("0 / 1")).toBeInTheDocument();
    expect(filter).toHaveAccessibleName("Only accounts with missing ESI (1)");
    await user.click(filter);
    expect(screen.getByRole("link", { name: "Affected Account" })).toBeInTheDocument();
    expect(screen.getByText("Missing Alt (Character ESI missing)")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Other Account" })).not.toBeInTheDocument();

    await user.click(screen.getByLabelText("Pending applicants only"));
    expect(screen.getByLabelText("Only accounts with missing ESI (0)")).toBeChecked();
    expect(screen.queryByRole("link", { name: "Affected Account" })).not.toBeInTheDocument();
    await user.click(screen.getByLabelText("Only accounts with missing ESI (0)"));
    expect(screen.getByRole("link", { name: "Other Account" })).toBeInTheDocument();
  });
});
