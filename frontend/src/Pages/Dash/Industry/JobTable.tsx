import { Fragment, useState } from "react";
import { Button, Table } from "react-bootstrap";
import { useTranslation } from "react-i18next";
import type { Dashboard } from "../../../api/industry";
import { isk, utcTime } from "./format";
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
  const { jobs, page, page_size: size, totals } = data;
  const pages = Math.ceil(totals.jobs / size);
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
            const product = job.names.product_type_id;
            const blueprint = job.names.blueprint_type_id;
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
                        {job.names.activity_id}
                        <small>#{job.job_id}</small>
                      </span>
                    </button>
                  </td>
                  <td data-label={t("Product / Blueprint")}>
                    {job.product_type_id ? product : blueprint}
                    <small>{job.product_type_id ? blueprint : product}</small>
                  </td>
                  <td data-label={t("Installer / Corporation")}>
                    {job.names.installer_id}
                    <small>{job.names.corporation_id}</small>
                  </td>
                  <td data-label={t("Facility / System")}>
                    {job.names.facility_id}
                    <small>{job.names.system_id}</small>
                  </td>
                  <td data-label={t("Runs")} className="text-end">
                    {job.runs.toLocaleString()}
                  </td>
                  <td data-label={t("Successful runs")} className="text-end">
                    {job.successful_runs?.toLocaleString() ?? "—"}
                  </td>
                  <td>
                    <span className={styles.status} data-state={job.state}>
                      {job.names.state}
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
                          <dt>{t("Recorded job cost")}</dt>
                          <dd>{isk(job.recorded_cost)}</dd>
                        </div>
                        {job.estimate && (
                          <>
                            <div>
                              <dt>{t("Estimated owner tax")}</dt>
                              <dd>{isk(job.estimate.owner_tax)}</dd>
                            </div>
                            <div>
                              <dt>{t("CCP / NPC fees")}</dt>
                              <dd>{isk(job.estimate.ccp_fees)}</dd>
                            </div>
                            <div>
                              <dt>{t("Estimated installation")}</dt>
                              <dd>{isk(job.estimate.installation)}</dd>
                            </div>
                          </>
                        )}
                        {job.estimate_unavailable && (
                          <div>
                            <dt>{t("Estimate unavailable")}</dt>
                            <dd>{job.estimate_unavailable}</dd>
                          </div>
                        )}
                        <div>
                          <dt>{t("Source")}</dt>
                          <dd>{job.names.source}</dd>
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
          "Expand a job to see fees, source and timestamps. A dash means data is unavailable. One run can produce multiple items.",
        )}
      </small>
    </section>
  );
}
