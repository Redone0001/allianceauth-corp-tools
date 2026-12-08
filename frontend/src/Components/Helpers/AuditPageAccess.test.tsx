import { fireEvent, render, screen } from "@testing-library/react";
import { StrictMode } from "react";
import { Link, MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import AuditPageAccess from "./AuditPageAccess";

afterEach(() => vi.unstubAllGlobals());

it("logs only changes to the page path during in-app navigation", () => {
  const fetchPage = vi.fn().mockResolvedValue(new Response());
  vi.stubGlobal("fetch", fetchPage);
  render(
    <StrictMode>
      <MemoryRouter initialEntries={["/audit/r/0/account/overview"]}>
        <AuditPageAccess />
        <Link to="/audit/r/0/account/skills?filter=private-value">Skills</Link>
        <Link to="/audit/r/0/account/skills?filter=updated#section">Change filter</Link>
      </MemoryRouter>
    </StrictMode>,
  );

  expect(fetchPage).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Skills"));
  fireEvent.click(screen.getByText("Change filter"));
  expect(fetchPage).toHaveBeenCalledExactlyOnceWith("/audit/r/0/account/skills", {
    method: "HEAD",
    cache: "no-store",
    keepalive: true,
  });
});
