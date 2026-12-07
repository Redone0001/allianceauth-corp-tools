import Cookies from "js-cookie";
import { unwrap } from "./Api";

export type CharacterGroup = { id: number; name: string; character_ids: number[] };
export type GroupCharacter = { character_id: number; character_name: string };
export type CharacterGroups = {
  can_edit: boolean;
  groups: CharacterGroup[];
  characters: GroupCharacter[];
};
export const groupQueryKey = (id: string | undefined) => ["character-groups", id];

async function groupRequest<T>(url: string, init?: RequestInit): Promise<T> {
  return unwrap<T>(
    fetch(url, init).then(async (response) => {
      const body = await response.text();
      let payload: unknown;
      try {
        payload = body ? JSON.parse(body) : undefined;
      } catch {
        payload = body;
      }
      return response.ok
        ? { data: payload as T, response }
        : { error: payload, response };
    }),
  );
}

export async function getCharacterGroups(id: string | undefined): Promise<CharacterGroups> {
  return groupRequest<CharacterGroups>(`/audit/api/account/${Number(id) || 0}/groups`);
}
export async function changeCharacterGroup(
  id: string | undefined,
  method: "post" | "put" | "delete",
  path = "",
  data?: { name: string },
) {
  return groupRequest(`/audit/api/account/${Number(id) || 0}/groups${path}`, {
    method: method.toUpperCase(),
    body: data === undefined ? undefined : JSON.stringify(data),
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": Cookies.get("csrftoken") ?? "",
    },
  });
}
