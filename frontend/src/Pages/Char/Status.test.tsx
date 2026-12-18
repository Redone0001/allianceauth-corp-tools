import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { loadCharacterStatus } from "../../api/character";
import CharacterStatus from "./Status";

vi.mock("../../api/character", () => ({ loadCharacterStatus: vi.fn() }));

describe("CharacterStatus", () => {
  it("shows unlinked characters as issues in both card and table views", async () => {
    const main = {
      character_id: 1,
      character_name: "Main Character",
      corporation_id: 10,
      corporation_name: "Corp",
    };
    vi.mocked(loadCharacterStatus).mockResolvedValue({
      main,
      headers: ["Assets"],
      characters: [
        { character: main, active: true, last_updates: { Assets: "2026-01-01T00:00:00Z" } },
        {
          character: { ...main, character_id: 2, character_name: "Revoked Alt" },
          active: false,
          unlinked: true,
        },
      ],
    });
    const user = userEvent.setup();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <CharacterStatus />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const alt = await screen.findByText("Revoked Alt");
    expect(alt.closest(".card")).toHaveClass("border-danger");
    expect(screen.getByText("Character ESI missing")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("ESI authorization may have been revoked");

    await user.click(screen.getByLabelText("Only Show Issues"));
    expect(screen.queryByText("Main Character")).not.toBeInTheDocument();
    expect(screen.getByText("Revoked Alt")).toBeInTheDocument();

    await user.click(screen.getByLabelText("Display in Table Format"));
    expect(screen.getByText("Revoked Alt")).toBeInTheDocument();
    expect(screen.getByText("Character ESI missing")).toHaveClass("bg-danger");
    expect(screen.queryByText("No issues found — all characters are active.")).not.toBeInTheDocument();
  });

  it("shows biomassed characters on request without treating them as ESI issues", async () => {
    const main = {
      character_id: 1,
      character_name: "Main Character",
      corporation_id: 10,
      corporation_name: "Corp",
    };
    vi.mocked(loadCharacterStatus).mockResolvedValue({
      main,
      headers: [],
      characters: [{ character: main, active: true }],
      biomassed_characters: [
        {
          character: { ...main, character_id: 2, character_name: "Former Alt" },
          active: false,
          biomassed: true,
        },
      ],
    });
    const user = userEvent.setup();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <CharacterStatus />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await screen.findByText("Main Character");
    expect(screen.queryByText("Former Alt")).not.toBeInTheDocument();
    await user.click(screen.getByLabelText("Show Biomassed Characters"));
    expect(screen.getByText("Former Alt").closest(".card")).toHaveClass("border-secondary");
    expect(screen.getByText("Biomassed")).toBeInTheDocument();

    await user.click(screen.getByLabelText("Display in Table Format"));
    expect(screen.getByText("Biomassed")).toHaveClass("bg-secondary");
    await user.click(screen.getByLabelText("Only Show Issues"));
    expect(screen.queryByText("Former Alt")).not.toBeInTheDocument();
    expect(screen.getByText("No issues found — all characters are active.")).toBeInTheDocument();
  });
});
