import { useEffect, useState } from "react";
import type { ChartSpec } from "../../../packages/spec-types/src/generated.ts";
import type { Dataset } from "../../../packages/lab-runtime/src/explorer.ts";
// Axis ends show four significant digits; data values stay exact in the table.
const tick = (value: number) =>
  Number.isFinite(value) ? String(Number(value.toPrecision(4))) : "";

export function Chart({
  chart,
  data,
  rows,
  tableOnly,
  simulated = false,
}: {
  chart: ChartSpec;
  data: Dataset;
  rows: number[];
  tableOnly: boolean;
  simulated?: boolean;
}) {
  const [page, setPage] = useState(0);
  useEffect(() => setPage(0), [rows]);
  const names = [chart.x, ...chart.y];
  const numeric = names.every(
    (name) =>
      Object.hasOwn(data.columns, name) &&
      data.columns[name]?.every((value) => typeof value === "number"),
  );
  const extent = (names: string[]) => {
    let min = Infinity,
      max = -Infinity;
    for (const name of names)
      for (const row of rows) {
        const value = data.columns[name]?.[row];
        if (typeof value === "number") {
          min = Math.min(min, value);
          max = Math.max(max, value);
        }
      }
    return [min, max] as const;
  };
  const [xmin, xmax] = extent([chart.x]);
  const [ymin, ymax] = extent(chart.y);
  const scale = (value: number, min: number, max: number) => {
    // Dividing before subtracting also handles extreme finite input safely.
    const denominator = max / 2 - min / 2;
    return denominator ? (value / 2 - min / 2) / denominator : 0.5;
  };
  const render =
    numeric &&
    rows.length > 0 &&
    !tableOnly &&
    typeof SVGElement !== "undefined";
  const pageCount = Math.max(1, Math.ceil(rows.length / 100));
  return (
    <article className="chart">
      <h3>{chart.title}</h3>
      <p data-testid="row-count">{rows.length} selected rows</p>
      {render ? (
        <svg
          viewBox="0 0 640 360"
          role="img"
          aria-label={`${chart.title}: ${rows.length} ${simulated ? "simulated samples" : "observed rows"}`}
          data-testid="lab-chart"
        >
          <title>{chart.title}</title>
          <path d="M60 20 V300 H620" fill="none" stroke="currentColor" />
          {chart.y.map((name, series) => (
            <g key={name} className={`series series-${series % 4}`}>
              {rows.map((row) => (
                <circle
                  key={row}
                  data-row={row}
                  cx={
                    60 +
                    550 *
                      scale(Number(data.columns[chart.x]?.[row]), xmin, xmax)
                  }
                  cy={
                    300 -
                    270 * scale(Number(data.columns[name]?.[row]), ymin, ymax)
                  }
                  r="2"
                >
                  <title>{`${chart.x}: ${data.columns[chart.x]?.[row]}; ${name}: ${data.columns[name]?.[row]}`}</title>
                </circle>
              ))}
            </g>
          ))}
          <text x="60" y="325">
            {tick(xmin)}
          </text>
          <text x="570" y="325">
            {tick(xmax)}
          </text>
          <text x="5" y="25">
            {tick(ymax)}
          </text>
          <text x="5" y="295">
            {tick(ymin)}
          </text>
          <text x="180" y="350">
            {chart.x} ({data.units[chart.x]})
          </text>
        </svg>
      ) : (
        <p>
          {rows.length
            ? "Chart unavailable; inspect the selected rows below."
            : "No rows match these filters."}
        </p>
      )}
      <p>
        Y:{" "}
        {chart.y
          .map((name) => `${name} (${data.units[name] ?? "unit unavailable"})`)
          .join(", ")}
      </p>
      <details open={!render}>
        <summary>Selected rows · static data table</summary>
        <div className="table-scroll">
          <table>
            <caption>
              {chart.title} · page {page + 1} of {pageCount}
            </caption>
            <thead>
              <tr>
                <th scope="col">Row</th>
                {names.map((name) => (
                  <th key={name} scope="col">
                    {name} ({data.units[name]})
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.slice(page * 100, (page + 1) * 100).map((row) => (
                <tr key={row}>
                  <th scope="row">{row + 1}</th>
                  {names.map((name) => (
                    <td key={name}>
                      {data.columns[name]?.[row] ?? "Unavailable"}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <button disabled={page === 0} onClick={() => setPage(page - 1)}>
          Previous rows
        </button>{" "}
        <button
          disabled={page + 1 >= pageCount}
          onClick={() => setPage(page + 1)}
        >
          Next rows
        </button>
      </details>
    </article>
  );
}
