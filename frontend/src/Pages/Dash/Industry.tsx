import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Button, Form } from "react-bootstrap";
import { useTranslation } from "react-i18next";
import Select, { type StylesConfig } from "react-select";
import { bootstrapSelectStyles } from "../../Components/Helpers/reactSelectTheme";
import { PanelLoader } from "../../Components/Loaders/loaders";
import { type Dashboard, type Dimension, type Group, loadIndustry } from "../../api/industry";
import JobTable from "./Industry/JobTable";
import { utcTime } from "./Industry/format";
import Trend from "./Industry/Trend";
import styles from "./Industry/Industry.module.css";

type Filter = { field: Dimension; key: Group["key"]; label: string };
type SelectGroup = (field: Dimension, group: Group) => void;

function Coverage({ data }: { data: Dashboard }) {
  const { t } = useTranslation();
  const sources = [
    { label: t("Characters"), coverage: data.characters },
    { label: t("Corporations"), coverage: data.corporations },
  ];
  return (
    <details className={styles.coverage}>
      <summary>
        <span className="fw-semibold">{t("Data coverage")}</span>
        {sources.map(
          ({ label, coverage }) =>
            coverage && (
              <span key={label}>
                {label} {coverage.checked}/{coverage.visible} ·{" "}
                {coverage.latest
                  ? t("latest {{time}} UTC", { time: utcTime(coverage.latest) })
                  : t("no recorded checks")}
              </span>
            ),
        )}
      </summary>
      <div className="pt-2">
        {sources.map(
          ({ label, coverage }) =>
            coverage && (
              <p key={label} className="mb-1">
                <strong>{label}</strong>{" "}
                {t(
                  "{{checked}} of {{visible}} visible audits have an industry check on record.",
                  coverage,
                )}{" "}
                {coverage.oldest &&
                  t("Oldest check {{time}} UTC.", { time: utcTime(coverage.oldest) })}
              </p>
            ),
        )}
        <p className="mb-1">
          {t(
            "Only stored jobs are available. Checks can be missing or out of date, and earlier history may be incomplete. Reload reads the local database.",
          )}
        </p>
        <p className="mb-1">
          {t(
            "Each job ID counts once. Corporation names require a visible corporation job. A character record alone does not establish who owned the job.",
          )}
        </p>
        <p className="mb-0">
          {t(
            "Delivery totals use recorded completion times. Jobs without a completion time can appear by their scheduled end. Only delivered jobs with a recorded result contribute to successful runs.",
          )}
        </p>
      </div>
    </details>
  );
}

function Summary({ data, select }: { data: Dashboard; select: SelectGroup }) {
  const { t } = useTranslation();
  const { totals, breakdowns } = data;
  const statuses = [
    { state: "active", title: t("In progress"), color: styles.started },
    { state: "ready", title: t("Ready for delivery"), color: styles.ready },
    { state: "delivered", title: t("Delivered"), color: styles.delivered },
  ];
  const other = breakdowns.state.filter((row) => !statuses.some(({ state }) => state === row.key));
  const runs = (count: number) =>
    t("{{value}} run", {
      count,
      value: count.toLocaleString(),
      defaultValue_other: "{{value}} runs",
    });
  return (
    <>
      <div className={styles.summary}>
        <div>
          <span>{t("Total jobs")}</span>
          <strong>{totals.jobs.toLocaleString()}</strong>
          <small>{runs(totals.runs)}</small>
        </div>
        {statuses.map(({ state, title, color }) => {
          const group = breakdowns.state.find((row) => row.key === state);
          return (
            <button
              type="button"
              className={color}
              key={state}
              disabled={!group}
              onClick={() => group && select("state", group)}
            >
              <span>{title}</span>
              <strong>{(group?.jobs ?? 0).toLocaleString()}</strong>
              <small>{runs(group?.runs ?? 0)}</small>
            </button>
          );
        })}
        <div>
          <span>{t("Successful runs")}</span>
          <strong>{totals.successful_runs?.toLocaleString() ?? "—"}</strong>
          <small>
            {totals.reporting_jobs
              ? t("{{count}} job reporting", {
                  count: totals.reporting_jobs,
                  defaultValue_other: "{{count}} jobs reporting",
                })
              : t("No reported results")}
          </small>
        </div>
      </div>
      {other.length > 0 && (
        <div className="d-flex flex-wrap gap-2 align-items-center mt-2">
          {other.map((group) => (
            <Button
              key={group.key}
              variant="outline-secondary"
              className={group.key === "past_due" ? styles.overdue : undefined}
              size="sm"
              onClick={() => select("state", group)}
            >
              {group.name} · {group.jobs.toLocaleString()}
            </Button>
          ))}
        </div>
      )}
    </>
  );
}

function Breakdown({
  data,
  fields,
  select,
}: {
  data: Dashboard;
  fields: Record<Dimension, string>;
  select: SelectGroup;
}) {
  const { t } = useTranslation();
  const [dimension, setDimension] = useState<Dimension>("activity_id");
  const groups = data.breakdowns[dimension];
  return (
    <section className={styles.panel}>
      <div className="d-flex align-items-center justify-content-between gap-2 mb-2">
        <h2 className="h5 mb-0">
          {t("Breakdown")}{" "}
          <span className="text-body-secondary">({groups.length.toLocaleString()})</span>
        </h2>
        <Form.Select
          size="sm"
          className="w-auto"
          aria-label={t("Group by")}
          value={dimension}
          onChange={(event) => setDimension(event.target.value as Dimension)}
        >
          {Object.entries(fields).map(([field, label]) => (
            <option key={field} value={field}>
              {label}
            </option>
          ))}
        </Form.Select>
      </div>
      <div className={styles.groupList} key={dimension}>
        <table className="table table-sm table-borderless mb-0 text-end align-middle">
          <thead>
            <tr>
              <th className="text-start">{fields[dimension]}</th>
              <th>{t("Jobs")}</th>
              <th>{t("Runs")}</th>
              <th>{t("Successful runs")}</th>
            </tr>
          </thead>
          <tbody>
            {groups.map((group) => (
              <tr key={group.key}>
                <td className="text-start">
                  <button
                    type="button"
                    title={t("Filter by {{name}}", { name: group.name })}
                    onClick={() => select(dimension, group)}
                  >
                    {group.name}
                    <span className={styles.track}>
                      <span style={{ width: String((100 * group.jobs) / groups[0].jobs) + "%" }} />
                    </span>
                  </button>
                </td>
                <td>{group.jobs.toLocaleString()}</td>
                <td>{group.runs.toLocaleString()}</td>
                <td>{group.successful_runs?.toLocaleString() ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export default function IndustryDashboard() {
  const { t } = useTranslation();
  const [days, setDays] = useState(30);
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState<readonly Filter[]>([]);
  const [search, setSearch] = useState("");
  const query = {
    days,
    page,
    ...Object.fromEntries(filters.map(({ field, key }) => [field, key])),
  };
  const { data, isFetching, refetch } = useQuery({
    queryKey: ["industry", query],
    queryFn: ({ signal }) => loadIndustry(query, signal),
    placeholderData: keepPreviousData,
    gcTime: 0,
    throwOnError: true,
  });
  if (!data) return <PanelLoader message={t("Loading industry jobs…")} />;

  const fields: Record<Dimension, string> = {
    activity_id: t("Activity"),
    product_type_id: t("Product"),
    blueprint_type_id: t("Blueprint"),
    facility_id: t("Facility"),
    system_id: t("System"),
    corporation_id: t("Corporation"),
    installer_id: t("Installer"),
    state: t("Status"),
    source: t("Source"),
  };
  const option = (field: Dimension, group: Group): Filter => ({
    field,
    key: group.key,
    label: [fields[field], group.name].join(" · "),
  });
  const update = (selected: readonly Filter[]) => {
    setFilters(selected);
    setPage(1);
  };
  const select: SelectGroup = (field, group) => {
    const rest = filters.filter((filter) => filter.field !== field);
    const active = filters.some((filter) => filter.field === field && filter.key === group.key);
    update(active ? rest : [...rest, option(field, group)]);
  };
  const term = search.trim().toLocaleLowerCase();
  const options = (Object.keys(fields) as Dimension[])
    .filter((field) => !filters.some((filter) => filter.field === field))
    .flatMap((field) =>
      data.breakdowns[field]
        .filter(
          ({ name, key }) =>
            !term || [fields[field], name, key].join(" ").toLocaleLowerCase().includes(term),
        )
        .slice(0, 10)
        .map((group) => option(field, group)),
    );

  return (
    <div className={styles.dashboard} aria-busy={isFetching}>
      <header className={styles.header}>
        <div>
          <h1 className="h3 mb-1">{t("Industry Dashboard")}</h1>
          <div className="text-body-secondary">
            {data.since} – {data.as_of.slice(0, 10)} UTC · {t("Includes earlier open jobs")}
          </div>
        </div>
        <div className="d-flex align-items-center gap-2">
          <Form.Select
            aria-label={t("Period")}
            value={days}
            onChange={(event) => {
              setDays(Number(event.target.value));
              setPage(1);
            }}
          >
            {[7, 30, 90, 365].map((n) => (
              <option key={n} value={n}>
                {t("Last {{count}} days", { count: n })}
              </option>
            ))}
            <option value={0}>{t("All stored history")}</option>
          </Form.Select>
          <Button variant="outline-secondary" disabled={isFetching} onClick={() => refetch()}>
            {isFetching ? t("Loading…") : t("Reload")}
          </Button>
        </div>
      </header>
      <Coverage data={data} />
      <div className="mb-3">
        <Select<Filter, true>
          isMulti
          value={filters}
          onChange={update}
          options={options}
          styles={bootstrapSelectStyles as StylesConfig<Filter, true>}
          getOptionValue={({ field, key }) => [field, key].join("-")}
          onInputChange={setSearch}
          filterOption={null}
          aria-label={t("Filter jobs")}
          placeholder={t("Filter by activity, item, location, pilot, corporation or status…")}
          noOptionsMessage={() => t("No matching filters")}
        />
      </div>
      <Summary data={data} select={select} />
      {data.totals.jobs ? (
        <>
          <div className={styles.insights}>
            <Trend data={data.trend} monthly={days === 0 || days > 90} />
            <Breakdown data={data} fields={fields} select={select} />
          </div>
          <JobTable data={data} setPage={setPage} />
        </>
      ) : (
        <div className="text-center py-5">
          <h2 className="h5">{t("No matching industry jobs")}</h2>
          {filters.length ? (
            <Button variant="outline-primary" onClick={() => update([])}>
              {t("Clear filters")}
            </Button>
          ) : (
            <p>{t("Try a longer period or check the industry data coverage above.")}</p>
          )}
        </div>
      )}
    </div>
  );
}
