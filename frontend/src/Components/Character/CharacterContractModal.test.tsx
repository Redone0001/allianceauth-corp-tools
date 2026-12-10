import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import CharacterContractModal from "./CharacterContractModal";
import { postContractItemsRefresh } from "../../api/character";
import { components } from "../../api/CtApi";

vi.mock("../../api/character", () => ({
  postContractItemsRefresh: vi.fn(),
}));

const renderModal = (data: components["schemas"]["CharacterContract"] | null, canRefresh = true) => {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <CharacterContractModal
        data={data}
        shown
        setShown={() => {}}
        characterID={42}
        canRefresh={canRefresh}
      />
    </QueryClientProvider>,
  );
};

const baseContract: components["schemas"]["CharacterContract"] = {
  character: "Some Character",
  contract: 555,
  items: [],
  contract_type: "item_exchange",
  days_to_complete: 0,
  collateral: 0,
  buyout: 0,
  price: 0,
  reward: 0,
  volume: 0,
  status: "outstanding",
  for_corporation: false,
  own_account: false,
};

describe("CharacterContractModal repull items button", () => {
  it("requests items for the character on the contract row", async () => {
    vi.mocked(postContractItemsRefresh).mockResolvedValue({ message: "Requested Update!" });
    renderModal({ ...baseContract, character_id: 43 });

    fireEvent.click(screen.getByRole("button", { name: /Repull Items/i }));

    await waitFor(() => {
      expect(postContractItemsRefresh).toHaveBeenCalledWith(43, 555);
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Requested Update!");
  });

  it("disables the button while there is no contract loaded", () => {
    renderModal(null);
    expect(screen.getByRole("button", { name: /Repull Items/i })).toBeDisabled();
  });

  it("hides the button when reviewing an applicant read-only", () => {
    renderModal(baseContract, false);
    expect(screen.queryByRole("button", { name: /Repull Items/i })).not.toBeInTheDocument();
    expect(screen.getByText("No contract items are available.")).toBeInTheDocument();
  });
});
