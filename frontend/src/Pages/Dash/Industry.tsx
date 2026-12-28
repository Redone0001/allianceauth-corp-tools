import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Form } from "react-bootstrap";
import { useTranslation } from "react-i18next";
import Select, { type StylesConfig } from "react-select";
import { bootstrapSelectStyles } from "../../Components/Helpers/reactSelectTheme";
import { getHttpStatus } from "../../Components/Helpers/errors";
import { PanelLoader } from "../../Components/Loaders/loaders";
import {
  type Dashboard,
  type Dimension,
  type Group,
  type IndustryFilters,
  loadIndustry,
} from "../../api/industry";
import JobTable from "./Industry/JobTable";
import InstallationCosts from "./Industry/InstallationCosts";
import { isk, utcTime } from "./Industry/format";
import Trend from "./Industry/Trend";
import styles from "./Industry/Industry.module.css";

type Filter = { field: Dimension; key: Group["key"]; label: string };
type SelectGroup = (field: Dimension, group: Group) => void;

const throwOnError = (error: unknown) =>
  ![0, 408, 502, 503, 504].includes(getHttpStatus(error) ?? -1);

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
            "Only stored jobs are available. Checks can be missing or out of date, and earlier history may be incomplete. Summaries can be reused for up to one minute. Reload reads the local database.",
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
  selectFacilities,
  dimension,
  page,
  onChange,
  busy,
}: {
  data: Dashboard;
  fields: Record<Dimension, string>;
  select: SelectGroup;
  selectFacilities: (groups: Group[]) => void;
  dimension: Dimension;
  page: number;
  onChange: (field: Dimension, page: number) => void;
  busy: boolean;
}) {
  const { t } = useTranslation();
  const groups = data.breakdowns[dimension];
  const count = data.group_counts[dimension];
  const pages = Math.ceil(count / data.group_size);
  const [picked, setPicked] = useState<Group[]>([]);
  const multiple = dimension === "facility_id" && count > 1 && data.fees.planner;
  return (
    <section className={styles.panel}>
      <div className="d-flex align-items-center justify-content-between gap-2 mb-2">
        <h2 className="h5 mb-0">
          {t("Breakdown")} <span className="text-body-secondary">({count.toLocaleString()})</span>
        </h2>
        <Form.Select
          id="industry-breakdown"
          size="sm"
          className="w-auto"
          aria-label={t("Group by")}
          value={dimension}
          onChange={(event) => {
            setPicked([]);
            onChange(event.target.value as Dimension, 1);
          }}
        >
          {Object.entries(fields).map(([field, label]) => (
            <option key={field} value={field}>
              {label}
            </option>
          ))}
        </Form.Select>
      </div>
      {multiple && (
        <div className="d-flex flex-wrap gap-2 align-items-center mb-2 small">
          {picked.length ? (
            <>
              <Button size="sm" onClick={() => selectFacilities(picked)} disabled={busy}>
                {t("Filter to selection ({{count}})", { count: picked.length })}
              </Button>
              <Button size="sm" variant="link" onClick={() => setPicked([])}>
                {t("Clear selection")}
              </Button>
            </>
          ) : (
            <span className="text-body-secondary">
              {t("Select facilities to combine their totals.")}
            </span>
          )}
        </div>
      )}
      <div className={styles.groupList} key={[dimension, page].join("-")}>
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
                  <div className="d-flex gap-2 align-items-start">
                    {multiple && (
                      <Form.Check
                        aria-label={t("Include {{name}}", { name: group.name })}
                        checked={picked.some((row) => row.key === group.key)}
                        disabled={
                          busy ||
                          (picked.length >= 100 && !picked.some((row) => row.key === group.key))
                        }
                        onChange={(event) => {
                          setPicked(
                            event.target.checked
                              ? [...picked, group]
                              : picked.filter((row) => row.key !== group.key),
                          );
                        }}
                      />
                    )}
                    <button
                      type="button"
                      title={t("Filter by {{name}}", { name: group.name })}
                      onClick={() => select(dimension, group)}
                    >
                      {group.name}
                      {dimension === "facility_id" && data.fees.planner && (
                        <small className="d-block text-body-secondary">
                          {t("Owner tax {{amount}} · {{priced}}/{{jobs}} jobs", {
                            amount: isk(group.owner_tax),
                            priced: group.estimated_jobs,
                            jobs: group.jobs,
                          })}
                        </small>
                      )}
                      <span className={styles.track}>
                        <span
                          style={{ width: String((100 * group.jobs) / groups[0].jobs) + "%" }}
                        />
                      </span>
                    </button>
                  </div>
                </td>
                <td>{group.jobs.toLocaleString()}</td>
                <td>{group.runs.toLocaleString()}</td>
                <td>{group.successful_runs?.toLocaleString() ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {(pages > 1 || page > 1) && (
        <div className="d-flex align-items-center justify-content-end gap-2 small mt-2">
          <Button
            size="sm"
            variant="outline-secondary"
            disabled={busy || page <= 1}
            onClick={() => onChange(dimension, page - 1)}
          >
            {t("Previous groups")}
          </Button>
          {t("{{page}} / {{pages}}", { page, pages })}
          <Button
            size="sm"
            variant="outline-secondary"
            disabled={busy || page >= pages}
            onClick={() => onChange(dimension, page + 1)}
          >
            {t("Next groups")}
          </Button>
        </div>
      )}
    </section>
  );
}

function option(fields: Record<Dimension, string>, field: Dimension, group: Group): Filter {
  return { field, key: group.key, label: [fields[field], group.name].join(" · ") };
}

function JobFilters({
  data,
  fields,
  query,
  filters,
  update,
}: {
  data: Dashboard;
  fields: Record<Dimension, string>;
  query: IndustryFilters;
  filters: readonly Filter[];
  update: (selected: readonly Filter[]) => void;
}) {
  const { t } = useTranslation();
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const term = search.trim().toLocaleLowerCase().slice(0, 100);
  const remote = !!term && Object.values(data.group_counts).some((n) => n > data.group_size);
  useEffect(() => {
    if (!remote) return;
    const timer = setTimeout(() => setDebounced(term), 250);
    return () => clearTimeout(timer);
  }, [term, remote]);
  const {
    data: matches,
    isFetching,
    isError,
  } = useQuery({
    queryKey: ["industry-search", query, debounced],
    queryFn: ({ signal }) => loadIndustry({ ...query, search: debounced }, signal),
    enabled: remote && term === debounced,
    retry: false,
    refetchOnReconnect: false,
    throwOnError,
    gcTime: 0,
  });
  const result = remote && term === debounced && matches ? matches : data;
  const options = (Object.keys(fields) as Dimension[])
    .filter((field) => !filters.some((filter) => filter.field === field))
    .flatMap((field) =>
      result.breakdowns[field]
        .filter(
          ({ name, key }) =>
            !term || [fields[field], name, key].join(" ").toLocaleLowerCase().includes(term),
        )
        .slice(0, 10)
        .map((group) => option(fields, field, group)),
    );
  return (
    <Select<Filter, true>
      isMulti
      value={filters}
      onChange={update}
      options={options}
      styles={bootstrapSelectStyles as StylesConfig<Filter, true>}
      getOptionValue={({ field, key }) => [field, key].join("-")}
      onInputChange={setSearch}
      filterOption={null}
      isLoading={remote && (term !== debounced || isFetching)}
      aria-label={t("Filter jobs")}
      placeholder={t("Filter by activity, item, location, pilot, corporation or status…")}
      noOptionsMessage={() =>
        isError && remote && term === debounced
          ? t("Filter search is busy. Try again shortly.")
          : t("No matching filters")
      }
    />
  );
}

export default function IndustryDashboard() {
  const { t } = useTranslation();
  const [days, setDays] = useState(30);
  const [installedSince, setInstalledSince] = useState("");
  const [draftDate, setDraftDate] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState<readonly Filter[]>([]);
  const [dimension, setDimension] = useState<Dimension>("activity_id");
  const [groupPage, setGroupPage] = useState(1);
  const reload = useRef(false);
  const facilities = filters.filter((filter) => filter.field === "facility_id");
  const criteria = {
    ...(installedSince ? { installed_since: installedSince } : { days }),
    ...Object.fromEntries(
      filters.filter(({ field }) => field !== "facility_id").map(({ field, key }) => [field, key]),
    ),
    ...(facilities.length > 1
      ? { facility_ids: facilities.map((item) => Number(item.key)) }
      : { facility_id: facilities.length ? Number(facilities[0].key) : undefined }),
  };
  const query = {
    ...criteria,
    page,
    ...(groupPage > 1 ? { group_by: dimension, group_page: groupPage } : {}),
  };
  const changePeriod = (period: number, since = "") => {
    setDays(period);
    setInstalledSince(since);
    setDraftDate(since || null);
    setGroupPage(1);
    setPage(1);
  };
  const { data, isFetching, isError, error, refetch } = useQuery({
    queryKey: ["industry", criteria, page, groupPage, groupPage > 1 ? dimension : null],
    queryFn: ({ signal }) => {
      const reuse = !reload.current;
      reload.current = false;
      return loadIndustry(query, signal, reuse);
    },
    retry: false,
    placeholderData: (previous, previousQuery) =>
      JSON.stringify(previousQuery?.queryKey[1]) === JSON.stringify(criteria)
        ? previous
        : undefined,
    gcTime: 0,
    refetchOnReconnect: false,
    throwOnError,
  });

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
  const update = (selected: readonly Filter[]) => {
    setFilters(selected);
    setGroupPage(1);
    setPage(1);
  };
  const select: SelectGroup = (field, group) => {
    const rest = filters.filter((filter) => filter.field !== field);
    const active =
      filters.length - rest.length === 1 &&
      filters.some((filter) => filter.field === field && filter.key === group.key);
    update(active ? rest : [...rest, option(fields, field, group)]);
  };
  return (
    <div className={styles.dashboard} aria-busy={isFetching}>
      <header className={styles.header}>
        <div>
          <h1 className="h3 mb-1">{t("Industry Dashboard")}</h1>
          {data && (
            <div className="text-body-secondary">
              {data.since} – {data.as_of.slice(0, 10)} UTC ·{" "}
              {installedSince ? t("Installed in this period") : t("Includes earlier open jobs")}
            </div>
          )}
        </div>
        <div className="d-flex flex-wrap align-items-center gap-2">
          <Form.Select
            aria-label={t("Period")}
            className="w-auto"
            value={draftDate === null ? days : "since"}
            onChange={(event) => {
              const value = event.target.value;
              if (value === "since") setDraftDate(data?.since ?? "");
              else changePeriod(Number(value));
            }}
          >
            {[7, 30, 90, 365].map((n) => (
              <option key={n} value={n}>
                {t("Last {{count}} days", { count: n })}
              </option>
            ))}
            <option value={0}>{t("All stored history")}</option>
            <option value="since">{t("Installed since…")}</option>
          </Form.Select>
          {draftDate !== null && (
            <form
              className="d-flex gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                changePeriod(0, draftDate);
              }}
            >
              <Form.Control
                type="date"
                required
                aria-label={t("Installed since (UTC)")}
                min="2003-01-01"
                max={new Date().toISOString().slice(0, 10)}
                value={draftDate}
                onChange={(event) => setDraftDate(event.target.value)}
              />
              <Button type="submit" disabled={!draftDate || draftDate === installedSince}>
                {t("Apply")}
              </Button>
            </form>
          )}
          <Button
            variant="outline-secondary"
            disabled={isFetching}
            onClick={() => {
              reload.current = true;
              void refetch();
            }}
          >
            {isFetching ? t("Loading…") : t("Reload")}
          </Button>
        </div>
      </header>
      {isError && (
        <Alert variant="warning">
          {getHttpStatus(error) === 503
            ? t("Industry data is busy. Try again shortly or choose a shorter period.")
            : t(
                "The server could not return industry jobs in time. Reload or choose a shorter period.",
              )}
          {days !== 7 && (
            <Button className="ms-2" size="sm" onClick={() => changePeriod(7)}>
              {t("Try 7 days")}
            </Button>
          )}
        </Alert>
      )}
      {!data && isFetching && <PanelLoader message={t("Loading industry jobs…")} />}
      {data && (
        <>
          <Coverage data={data} />
          <div className="mb-3">
            <JobFilters {...{ data, fields, query, filters, update }} />
          </div>
          {isFetching && (
            <div role="status" className="small text-body-secondary mb-2">
              {t("Updating industry results…")}
            </div>
          )}
          <Summary data={data} select={select} />
          {data.totals.jobs ? (
            <>
              <InstallationCosts
                data={data}
                showFacilities={() => {
                  setGroupPage(1);
                  setDimension("facility_id");
                  document.getElementById("industry-breakdown")?.focus();
                }}
              />
              <div className={styles.insights}>
                <Trend data={data.trend} monthly={data.monthly} />
                <Breakdown
                  key={JSON.stringify(criteria)}
                  {...{ data, fields, select, dimension }}
                  selectFacilities={(selected) =>
                    update([
                      ...filters.filter(({ field }) => field !== "facility_id"),
                      ...selected.map((group) => option(fields, "facility_id", group)),
                    ])
                  }
                  page={groupPage}
                  busy={isFetching}
                  onChange={(field, groupPage) => {
                    setDimension(field);
                    setGroupPage(groupPage);
                  }}
                />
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
        </>
      )}
    </div>
  );
}
