import { CharacterPortrait, CorporationLogo } from "../../Components/EveImages/EveImages";
import TableWrapper from "../../Components/Tables/BaseTable/TableWrapper";
import { components } from "../../api/CtApi";
import { getCharacterList } from "../../api/character";
import { ColumnDef, createColumnHelper } from "@tanstack/react-table";
import { useTranslation } from "react-i18next";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { useState } from "react";
import { Form } from "react-bootstrap";

const AccountList = () => {
  const { t } = useTranslation();
  const [pendingOnly, setPendingOnly] = useState(false);
  const [membersOnly, setMembersOnly] = useState(false);
  const [missingEsiOnly, setMissingEsiOnly] = useState(false);
  const [showBiomassed, setShowBiomassed] = useState(false);

  const { data, isFetching } = useQuery({
    queryKey: ["list"],
    queryFn: () => getCharacterList(),
    refetchOnWindowFocus: true,
  });
  const columnHelper = createColumnHelper<components["schemas"]["AccountStatus"]>();

  const columns: ColumnDef<components["schemas"]["AccountStatus"], unknown>[] = [
    columnHelper.accessor("main.character_name", {
      header: t("Character"),
      cell: (cell) => (
        <div className="d-flex align-items-center text-nowrap gap-2">
          <CharacterPortrait size={32} character_id={cell.row.original.main.character_id} />
          <Link to={{ pathname: `/audit/r/${cell.row.original.main.character_id}/` }}>
            {cell.getValue()}
          </Link>
          {cell.row.original.orphan && (
            <span className="badge bg-warning text-dark ms-1">{t("Orphan")}</span>
          )}
        </div>
      ),
    }),
    columnHelper.accessor("main.corporation_name", {
      header: t("Main Corporation"),
      cell: (cell) => (
        <div className="text-nowrap">
          <CorporationLogo size={32} corporation_id={cell.row.original.main.corporation_id} />{" "}
          {cell.getValue()}
        </div>
      ),
    }),
    columnHelper.accessor((row) => row.characters?.filter((c) => c.active).length ?? 0, {
      id: "active_count",
      header: t("Active"),
      enableColumnFilter: false,
      cell: (cell) => {
        const active = cell.getValue<number>();
        const total =
          cell.row.original.characters?.filter((character) => !character.biomassed).length ?? 0;
        return (
          <span className={active < total ? "text-warning" : "text-success"}>
            {active} / {total}
          </span>
        );
      },
    }),
    columnHelper.accessor("characters", {
      header: t("Characters"),
      cell: (props) =>
        props.getValue() ? (
          <div className="d-flex flex-wrap text-center">
            {props.getValue()!.map((char) => (
              <span
                key={char.character.character_id}
                className={
                  char.biomassed
                    ? "badge mx-1 my-1 text-bg-secondary padded-label"
                    : `badge mx-1 my-1 text-body padded-label aa-callout-sm aa-callout aa-callout-${
                        char.active ? "success" : "danger"
                      }`
                }
              >
                {char.character.character_name}
                {char.unlinked && ` (${t("Character ESI missing")})`}
                {char.biomassed && ` (${t("Biomassed")})`}
              </span>
            ))}
          </div>
        ) : (
          <></>
        ),
      filterFn: (row, _, filterValue) => {
        if (!filterValue) return true;
        const rowValue = row.original?.characters?.reduce(
          (p: string, c: components["schemas"]["CharacterStatus"]) =>
            p + "  " + c.character.character_name,
          "",
        );
        return rowValue ? rowValue.toLowerCase().includes(filterValue.toLowerCase()) : false;
      },
    }),
  ];

  const accounts =
    pendingOnly || membersOnly
      ? data?.filter(
          (account) =>
            (!pendingOnly || account.pending_group_applicant) &&
            (!membersOnly || account.led_group_member),
        )
      : data;
  const missingEsiAccounts = accounts?.filter((account) =>
    account.characters?.some((character) => character.unlinked),
  );
  const listedAccounts = missingEsiOnly ? missingEsiAccounts : accounts;
  const displayedAccounts = showBiomassed
    ? listedAccounts?.map((account) => ({
        ...account,
        characters: [...(account.characters ?? []), ...(account.biomassed_characters ?? [])],
      }))
    : listedAccounts;

  return (
    <>
      {(pendingOnly || data?.some((account) => account.pending_group_applicant)) && (
        <Form.Check
          className="mb-3"
          id="pending-applicants-only"
          label={t("Pending applicants only")}
          checked={pendingOnly}
          onChange={(event) => setPendingOnly(event.target.checked)}
        />
      )}
      {(membersOnly || data?.some((account) => account.led_group_member)) && (
        <Form.Check
          className="mb-3"
          id="group-members-only"
          label={t("Members of groups I lead")}
          checked={membersOnly}
          onChange={(event) => setMembersOnly(event.target.checked)}
        />
      )}
      <Form.Check
        className="mb-3"
        id="missing-esi-only"
        label={t("Only accounts with missing ESI ({{count}})", {
          count: missingEsiAccounts?.length ?? 0,
        })}
        checked={missingEsiOnly}
        disabled={!data && isFetching}
        onChange={(event) => setMissingEsiOnly(event.target.checked)}
      />
      <Form.Check
        className="mb-3"
        id="show-biomassed-characters"
        label={t("Show Biomassed Characters")}
        checked={showBiomassed}
        onChange={(event) => setShowBiomassed(event.target.checked)}
      />
      <TableWrapper data={displayedAccounts} {...{ isFetching, columns }} />
    </>
  );
};

export default AccountList;
