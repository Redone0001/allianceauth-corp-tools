import { useTranslation } from "react-i18next";
import type { Dashboard } from "../../../api/industry";
import { isk } from "./format";
import styles from "./Industry.module.css";

type Props = {
  data: Dashboard;
  showFacilities: () => void;
};

export default function InstallationCosts({ data, showFacilities }: Props) {
  const { t } = useTranslation();
  const { planner, recorded_cost, recorded_jobs } = data.fees;
  const jobs = data.totals.jobs.toLocaleString();
  const recorded = t("Recorded for {{count}} of {{jobs}} jobs", {
    count: recorded_jobs,
    jobs,
  });
  if (!planner) {
    return recorded_jobs ? (
      <div className="mt-2 small">
        {t("Recorded job cost")} <strong>{isk(recorded_cost)}</strong>
        <span className="text-body-secondary ms-2">{recorded}</span>
      </div>
    ) : null;
  }
  const { estimate, estimated_jobs, unavailable } = planner;
  return (
    <section className={`${styles.panel} ${styles.fees}`} aria-label={t("Installation costs")}>
      <div className="d-flex flex-wrap gap-2 align-items-center mb-3">
        <h2 className="h5 mb-0">{t("Installation costs")}</h2>
        <span className="small text-body-secondary">
          {t("Industry Planner · {{count}} of {{jobs}} jobs estimated", {
            count: estimated_jobs,
            jobs,
          })}
        </span>
        <button type="button" className="btn btn-link btn-sm ms-auto p-0" onClick={showFacilities}>
          {t("Owner tax by facility")}
        </button>
      </div>
      <dl className={styles.feeGrid}>
        <div>
          <dt>{t("Estimated owner tax")}</dt>
          <dd className={styles.delivered}>{isk(estimate?.owner_tax)}</dd>
        </div>
        <div>
          <dt>{t("CCP / NPC fees")}</dt>
          <dd>{isk(estimate?.ccp_fees)}</dd>
        </div>
        <div>
          <dt>{t("Estimated installation")}</dt>
          <dd>{isk(estimate?.installation)}</dd>
        </div>
        <div>
          <dt>{t("Recorded job cost")}</dt>
          <dd>{isk(recorded_cost)}</dd>
          <small className="text-body-secondary">{recorded}</small>
        </div>
      </dl>
      <details className="small text-body-secondary mt-2">
        <summary>
          {t("Current rates only. Actual receipts may differ.")}{" "}
          {estimated_jobs < data.totals.jobs
            ? t("Why some jobs are missing from the estimate")
            : t("How the estimate works")}
        </summary>
        {Object.keys(unavailable).length > 0 && (
          <ul className="my-2">
            {Object.entries(unavailable).map(([reason, count]) => (
              <li key={reason}>{t("{{reason}} ({{count}} jobs)", { reason, count })}</li>
            ))}
          </ul>
        )}
        <p className="mb-1 mt-2">
          {t(
            "Owner tax and CCP / NPC fees add up to the installation estimate. Station fees go entirely to CCP / NPCs. Recorded costs are shown separately.",
          )}
        </p>
        <p className="mb-1">
          {t(
            "Manufacturing and reactions use current facility settings, adjusted prices up to 48 hours old and system indices up to 6 hours old. Your Planner Alpha rate of {{rate}} applies to every estimate.",
            {
              rate: planner.alpha_tax_rate.toLocaleString(undefined, {
                style: "percent",
                maximumFractionDigits: 4,
              }),
            },
          )}
        </p>
        <p className="mb-0">
          {t(
            "Only visible jobs count. Filter by facility to estimate its income. Corporation identifies the job’s corporation. Historical ownership, rates and payments are unverified.",
          )}
        </p>
      </details>
    </section>
  );
}
