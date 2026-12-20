import { Fragment, useState } from "react";
import { Button, Table } from "react-bootstrap";
import { useTranslation } from "react-i18next";
import type { Dashboard, Dimension } from "../../../api/industry";
import { utcTime } from "./format";
import styles from "./Industry.module.css";

export default function JobTable({
  data,
  setPage,
}: {
  data: Dashboard;
  setPage: (page: number) => void;
}) {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState<number>();
  const { jobs, breakdowns, page, page_size: size, totals } = data;
  const pages = Math.ceil(totals.jobs / size);
  const names = new Map(
    (Object.keys(breakdowns) as Dimension[]).map((field) => [
      field,
      new Map(breakdowns[field].map((group) => [group.key, group.name])),
    ]),
  );
  const name = (field: Dimension, key: number | string | null) => names.get(field)?.get(key ?? 0);
  return (
    <section className={styles.panel}>
      <div className={styles.header}>
        <h2 className="h5 mb-0">
          {t("Jobs")} <span className="text-body-secondary">({totals.jobs.toLocaleString()})</span>
        </h2>
        <div className="d-flex align-items-center gap-2 small">
          {pages > 1 && (
            <>
              <Button
                size="sm"
                variant="outline-secondary"
                disabled={page <= 1}
                onClick={() => setPage(page - 1)}
              >
                {t("Previous")}
              </Button>
              {t("Page {{page}} of {{pages}}", { page, pages })}
              <Button
                size="sm"
                variant="outline-secondary"
                disabled={page >= pages}
                onClick={() => setPage(page + 1)}
              >
                {t("Next")}
              </Button>
            </>
          )}
        </div>
      </div>
      <Table hover responsive className={styles.jobs}>
        <thead>
          <tr>
            <th>{t("Activity / Job ID")}</th>
            <th>{t("Product / Blueprint")}</th>
            <th>{t("Installer / Corporation")}</th>
            <th>{t("Facility / System")}</th>
            <th className="text-end">{t("Runs")}</th>
            <th className="text-end">{t("Successful runs")}</th>
            <th>{t("Status / UTC")}</th>
          </tr>
        </thead>
        <tbody>
          {jobs.map((job) => {
            const open = expanded === job.job_id;
            const product = name("product_type_id", job.product_type_id);
            const blueprint = name("blueprint_type_id", job.blueprint_type_id);
            return (
              <Fragment key={job.job_id}>
                <tr className={styles.job}>
                  <td>
                    <button
                      type="button"
                      className={styles.toggle}
                      aria-expanded={open}
                      onClick={() => setExpanded(open ? undefined : job.job_id)}
                    >
                      <span aria-hidden="true">{open ? "▾" : "▸"}</span>
                      <span>
                        {name("activity_id", job.activity_id)}
                        <small>#{job.job_id}</small>
                      </span>
                    </button>
                  </td>
                  <td data-label={t("Product / Blueprint")}>
                    {job.product_type_id ? product : blueprint}
                    <small>{job.product_type_id ? blueprint : product}</small>
                  </td>
                  <td data-label={t("Installer / Corporation")}>
                    {name("installer_id", job.installer_id)}
                    <small>{name("corporation_id", job.corporation_id)}</small>
                  </td>
                  <td data-label={t("Facility / System")}>
                    {name("facility_id", job.facility_id)}
                    <small>{name("system_id", job.system_id)}</small>
                  </td>
                  <td data-label={t("Runs")} className="text-end">
                    {job.runs.toLocaleString()}
                  </td>
                  <td data-label={t("Successful runs")} className="text-end">
                    {job.successful_runs?.toLocaleString() ?? "—"}
                  </td>
                  <td>
                    <span className={styles.status} data-state={job.state}>
                      {name("state", job.state)}
                    </span>
                    <small>
                      {job.completed_date && job.state !== "undated"
                        ? utcTime(job.completed_date)
                        : t("End {{time}}", { time: utcTime(job.end_date) })}
                    </small>
                  </td>
                </tr>
                {open && (
                  <tr>
                    <td colSpan={7}>
                      <dl className={styles.detail}>
                        <div>
                          <dt>{t("Source")}</dt>
                          <dd>{name("source", job.source)}</dd>
                        </div>
                        <div>
                          <dt>{t("Stored status")}</dt>
                          <dd>{job.status}</dd>
                        </div>
                        <div>
                          <dt>{t("Started (UTC)")}</dt>
                          <dd>{utcTime(job.start_date)}</dd>
                        </div>
                        <div>
                          <dt>{t("Scheduled end (UTC)")}</dt>
                          <dd>{utcTime(job.end_date)}</dd>
                        </div>
                        <div>
                          <dt>{t("Recorded completion (UTC)")}</dt>
                          <dd>{job.completed_date ? utcTime(job.completed_date) : "—"}</dd>
                        </div>
                        <div>
                          <dt>{t("Installer ID")}</dt>
                          <dd>{job.installer_id}</dd>
                        </div>
                        <div>
                          <dt>{t("Facility ID")}</dt>
                          <dd>{job.facility_id}</dd>
                        </div>
                        <div>
                          <dt>{t("Product type ID")}</dt>
                          <dd>{job.product_type_id || "—"}</dd>
                        </div>
                        <div>
                          <dt>{t("Blueprint type ID")}</dt>
                          <dd>{job.blueprint_type_id || "—"}</dd>
                        </div>
                      </dl>
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </Table>
      <small className="text-body-secondary">
        {t(
          "Expand a job to see its source and timestamps. A dash means no result was recorded. One run can produce multiple items.",
        )}
      </small>
    </section>
  );
}
