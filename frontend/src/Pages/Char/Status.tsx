import { GroupedCharacters } from "../../Components/Character/GroupedCharacters";
import CharacterStatusPanels from "../../Components/Character/CharacterStatusPanels";
import CharacterStatusTable from "../../Components/Character/CharacterStatusTable";
import { loadCharacterStatus } from "../../api/character";
import { useState } from "react";
import { Card, Form, Alert } from "react-bootstrap";
import { useTranslation } from "react-i18next";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router";

const CharacterStatus = () => {
  const { t } = useTranslation();
  const { characterID } = useParams();
  const [table, setTable] = useState(false);
  const [issuesOnly, setIssuesOnly] = useState(false);
  const [showBiomassed, setShowBiomassed] = useState(false);
  const { data, isFetching, isError } = useQuery({
    queryKey: ["status", characterID],
    queryFn: () => loadCharacterStatus(characterID ? Number(characterID) : 0),
    initialData: { characters: [], main: undefined, headers: [] },
  });

  const filteredData = {
    ...data,
    characters: issuesOnly
      ? data.characters.filter((c) => !c.active)
      : [...data.characters, ...(showBiomassed ? (data.biomassed_characters ?? []) : [])],
  };

  return (
    <>
      <Card.Header className="text-end">
        <div className="d-flex flex-wrap justify-content-end gap-3">
          <Form.Check
            type="switch"
            id="issues-switch"
            label={t("Only Show Issues")}
            onChange={(event) => setIssuesOnly(event.target.checked)}
            defaultChecked={issuesOnly}
          />
          <Form.Check
            type="switch"
            id="biomassed-switch"
            label={t("Show Biomassed Characters")}
            onChange={(event) => setShowBiomassed(event.target.checked)}
            checked={showBiomassed}
          />
          <Form.Check
            type="switch"
            id="table-switch"
            label={t("Display in Table Format")}
            onChange={(event) => setTable(event.target.checked)}
            defaultChecked={table}
          />
        </div>
      </Card.Header>
      {data.characters.some((c) => c.unlinked) && (
        <Alert variant="danger" className="m-3">
          {t(
            "ESI is missing for previously linked characters in Auth. Their ESI authorization may have been revoked. The account owner can re-authorize characters they still own using Add Character.",
          )}
        </Alert>
      )}
      {isError ? (
        <Alert variant="danger" className="m-3 text-center">
          {t("Unable to load character status.")}
        </Alert>
      ) : !isFetching && filteredData.characters.length === 0 ? (
        <Alert variant="success" className="m-3 text-center">
          <i className="fa-solid fa-circle-check me-2" />
          {issuesOnly
            ? t("No issues found — all characters are active.")
            : t("No characters found.")}
        </Alert>
      ) : (
        <GroupedCharacters items={filteredData.characters}>
          {(characters) =>
            table ? (
              <CharacterStatusTable {...{ isFetching }} data={{ ...filteredData, characters }} />
            ) : (
              <CharacterStatusPanels {...{ isFetching }} data={{ ...filteredData, characters }} />
            )
          }
        </GroupedCharacters>
      )}
    </>
  );
};

export default CharacterStatus;
