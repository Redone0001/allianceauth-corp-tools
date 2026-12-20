import { ResponsiveBar } from "@nivo/bar";
import { useTranslation } from "react-i18next";
import { abbreviateNumber } from "../../../Components/Graphs/GraphHelpers";
import type { Dashboard } from "../../../api/industry";
import styles from "./Industry.module.css";

export default function Trend({ data, monthly }: { data: Dashboard["trend"]; monthly: boolean }) {
  const { t, i18n } = useTranslation();
  const series = [
    { key: "started", title: t("Started"), color: styles.started },
    { key: "delivered", title: t("Delivered"), color: styles.delivered },
  ] as const;
  const format = new Intl.DateTimeFormat(i18n.language, {
    month: "short",
    timeZone: "UTC",
    ...(monthly ? { year: "2-digit" } : { day: "numeric" }),
  });
  const label = (value: string) => format.format(new Date(value));
  const peak = Math.max(...data.flatMap(({ started, delivered }) => [started, delivered]));
  const ticks = data.filter((_, i) => i % Math.ceil(data.length / 5) === 0);
  return (
    <section className={styles.panel}>
      <div className={styles.header}>
        <h2 className="h5 mb-0">{monthly ? t("Monthly activity") : t("Daily activity")}</h2>
        <div className="d-flex gap-3 small">
          {series.map(({ key, title, color }) => (
            <span className={color} key={key}>
              {title}{" "}
              <strong>{data.reduce((sum, period) => sum + period[key], 0).toLocaleString()}</strong>
            </span>
          ))}
        </div>
      </div>
      <div className={styles.chart}>
        {peak === 0 ? (
          <p className="text-body-secondary">
            {t("No starts or recorded deliveries in this period.")}
          </p>
        ) : (
          <ResponsiveBar
            data={data}
            keys={["started", "delivered"]}
            indexBy="start"
            groupMode="grouped"
            colors={["var(--started)", "var(--delivered)"]}
            margin={{ top: 10, right: 24, bottom: 30, left: 36 }}
            padding={0.24}
            innerPadding={data.length > 40 ? 0 : 1}
            indexScale={{ type: "band", round: false }}
            enableLabel={false}
            animate={false}
            isFocusable
            role="img"
            ariaLabel={t("Jobs started and delivered in UTC")}
            barAriaLabel={({ id, indexValue, value }) =>
              [
                label(String(indexValue)),
                id === "started" ? t("Started") : t("Delivered"),
                value,
              ].join(" ")
            }
            axisBottom={{
              tickSize: 0,
              tickPadding: 9,
              tickValues: ticks.map(({ start }) => start),
              format: label,
            }}
            axisLeft={{
              tickSize: 0,
              tickPadding: 8,
              tickValues: Math.min(peak, 5),
              format: abbreviateNumber,
            }}
            gridYValues={Math.min(peak, 5)}
            theme={{
              axis: { ticks: { text: { fill: "var(--bs-secondary-color)" } } },
              grid: { line: { stroke: "var(--bs-border-color)", strokeDasharray: "3 4" } },
            }}
            tooltip={({ data: point }) => (
              <div className="bg-body text-body border rounded shadow-sm px-3 py-2 small">
                <strong>{monthly ? label(point.start) : point.start}</strong>
                {series.map(({ key, title, color }) => (
                  <div className={color} key={key}>
                    {title} {point[key]}
                  </div>
                ))}
              </div>
            )}
          />
        )}
      </div>
      <small className="text-body-secondary">
        {t("By start and delivery date in UTC. The current period is partial.")}
      </small>
    </section>
  );
}
