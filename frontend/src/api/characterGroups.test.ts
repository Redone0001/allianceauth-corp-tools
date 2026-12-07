import { afterEach, describe, expect, it, vi } from "vitest";
import { changeCharacterGroup, getCharacterGroups } from "./characterGroups";
import { ApiError } from "./Api";

afterEach(() => vi.unstubAllGlobals());

describe("character groups fetch integration", () => {
  it("loads the account's groups", async () => {
    const data = { can_edit: true, groups: [], characters: [] };
    const fetchMock = vi.fn().mockResolvedValue(Response.json(data));
    vi.stubGlobal("fetch", fetchMock);
    expect(await getCharacterGroups("123")).toEqual(data);
    expect(fetchMock).toHaveBeenCalledWith("/audit/api/account/123/groups", undefined);
  });

  it("sends JSON and CSRF on edits and accepts an empty delete response", async () => {
    document.cookie = "csrftoken=test-token";
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    await changeCharacterGroup("123", "put", "/7", { name: "Fleet" });
    expect(fetchMock).toHaveBeenCalledWith("/audit/api/account/123/groups/7", {
      method: "PUT", body: '{"name":"Fleet"}',
      headers: { "Content-Type": "application/json", "X-CSRFToken": "test-token" },
    });
    await expect(changeCharacterGroup("123", "delete", "/7")).resolves.toBeUndefined();
  });

  it("preserves plain-text permission failures as API errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("Forbidden", { status: 403 })));
    await expect(getCharacterGroups("123")).rejects.toMatchObject({
      name: "ApiError", status: 403, body: "Forbidden",
    });
  });

  it("normalizes network failures", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Offline")));
    await expect(getCharacterGroups("123")).rejects.toBeInstanceOf(ApiError);
  });
});
