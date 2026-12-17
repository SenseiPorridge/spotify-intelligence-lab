import { useEffect, useRef } from "react";
import * as echarts from "echarts";
import type { Result } from "./api";
import { fmt } from "./api";

// Categorical slots, dark-mode steps of the validated default palette (fixed order, never cycled).
export const SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];
const TEXT = "#efefef";
const TEXT2 = "#9c9c9c";
const GRID = "#2c2c2c";
const SEQ = ["#1757ac", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7", "#cce3fd"]; // blue, dark -> light on dark surface

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function xLabel(v: unknown, grain: string | null): string {
  if (typeof v === "string" && /^\d{4}-\d{2}-\d{2}$/.test(v)) {
    const [y, m, d] = v.split("-");
    if (grain === "year") return y;
    if (grain === "quarter") return `Q${Math.floor((+m - 1) / 3) + 1} ${y}`;
    if (grain === "month") return `${MONTHS[+m - 1]} ${y}`;
    return `${+d} ${MONTHS[+m - 1]} ${y}`;
  }
  if (grain === "hour" && typeof v === "number") return `${String(v).padStart(2, "0")}:00`;
  return String(v);
}

export function buildOption(r: Result): echarts.EChartsCoreOption | null {
  const grain = r.spec.time_grain;
  const base = {
    backgroundColor: "transparent",
    textStyle: { color: TEXT, fontFamily: "inherit" },
    animationDuration: 300,
  };
  const axisCommon = {
    axisLine: { lineStyle: { color: GRID } },
    axisTick: { show: false },
    axisLabel: { color: TEXT2 },
    splitLine: { lineStyle: { color: GRID } },
  };
  const valueFmt = (v: number) => fmt(v, r.spec.measure === "plays" || r.spec.measure === "streams" ? 0 : 1);

  if (r.view === "line" || (r.view === "bar" && r.spec.time_grain)) {
    const xs = r.rows.map((row) => xLabel(row[0], grain));
    const isLine = r.view === "line";
    const series = r.series.map((name, i) => ({
      name,
      type: isLine ? "line" : "bar",
      data: r.rows.map((row) => row[i + 1]),
      showSymbol: false,
      symbolSize: 8,
      lineStyle: { width: 2 },
      itemStyle: { color: SERIES[i % SERIES.length], borderRadius: [4, 4, 0, 0] },
      emphasis: { focus: "series" },
      endLabel: isLine && r.series.length > 1 && r.series.length <= 4
        ? { show: true, formatter: "{a}", color: TEXT, fontSize: 11 } : undefined,
    }));
    return {
      ...base,
      color: SERIES,
      grid: { left: 56, right: r.series.length > 1 && r.series.length <= 4 && isLine ? 140 : 24, top: r.series.length > 1 ? 64 : 24, bottom: 56 },
      legend: r.series.length > 1 ? { top: 0, textStyle: { color: TEXT }, type: "scroll", icon: "roundRect", itemWidth: 12, itemHeight: 4, itemGap: 28 } : undefined,
      tooltip: {
        trigger: "axis",
        axisPointer: { type: isLine ? "line" : "shadow" },
        valueFormatter: valueFmt,
        backgroundColor: "#262626", borderColor: GRID, textStyle: { color: TEXT },
      },
      xAxis: { type: "category", data: xs, ...axisCommon, splitLine: { show: false } },
      yAxis: { type: "value", name: r.measure_label, nameTextStyle: { color: TEXT2, align: "left", padding: [0, 0, 6, 0] }, ...axisCommon },
      dataZoom: xs.length > 60 ? [{ type: "inside" }, { type: "slider", height: 18, bottom: 8, textStyle: { color: TEXT2 } }] : undefined,
      series,
    };
  }

  if (r.view === "bar") {
    // Ranking or categorical bar: horizontal for named things, vertical for hour/weekday.
    const labelCol = r.columns.length === 3 ? 1 : 0;
    const valueCol = r.columns.length - 1;
    const named = r.columns.length === 3;
    const labels = r.rows.map((row) => String(row[labelCol]));
    const values = r.rows.map((row) => row[valueCol] as number);
    if (named) {
      return {
        ...base,
        grid: { left: 8, right: 64, top: 8, bottom: 8, containLabel: true },
        tooltip: { trigger: "item", valueFormatter: valueFmt, backgroundColor: "#262626", borderColor: GRID, textStyle: { color: TEXT } },
        xAxis: { type: "value", ...axisCommon },
        yAxis: { type: "category", data: labels, inverse: true, ...axisCommon, axisLabel: { color: TEXT, width: 260, overflow: "truncate" } },
        series: [{ type: "bar", data: values, barMaxWidth: 22, itemStyle: { color: SERIES[0], borderRadius: [0, 4, 4, 0] },
                   label: { show: true, position: "right", color: TEXT2, formatter: (p: any) => valueFmt(p.value) } }],
      };
    }
    return {
      ...base,
      grid: { left: 56, right: 16, top: 16, bottom: 32 },
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: valueFmt, backgroundColor: "#262626", borderColor: GRID, textStyle: { color: TEXT } },
      xAxis: { type: "category", data: labels.map((l) => xLabel(isNaN(+l) ? l : +l, r.spec.split_by)), ...axisCommon, splitLine: { show: false } },
      yAxis: { type: "value", ...axisCommon },
      series: [{ type: "bar", data: values, itemStyle: { color: SERIES[0], borderRadius: [4, 4, 0, 0] } }],
    };
  }

  if (r.view === "heatmap") {
    const days = r.series;
    const data: [number, number, number][] = [];
    let max = 0;
    r.rows.forEach((row, hi) => days.forEach((_, di) => {
      const v = (row[di + 1] as number) ?? 0;
      max = Math.max(max, v);
      data.push([hi, di, v]);
    }));
    return {
      ...base,
      grid: { left: 48, right: 16, top: 8, bottom: 84 },
      tooltip: {
        formatter: (p: any) => `${days[p.value[1]]} ${String(p.value[0]).padStart(2, "0")}:00<br/><b>${valueFmt(p.value[2])}</b> ${r.measure_label.toLowerCase()}`,
        backgroundColor: "#262626", borderColor: GRID, textStyle: { color: TEXT },
      },
      xAxis: { type: "category", data: r.rows.map((row) => `${String(row[0]).padStart(2, "0")}`), ...axisCommon, axisLabel: { color: TEXT2, interval: 2 }, splitLine: { show: false } },
      yAxis: { type: "category", data: days, inverse: true, ...axisCommon, splitLine: { show: false } },
      visualMap: { min: 0, max, calculable: false, text: [valueFmt(max), "0"], orient: "horizontal", left: "center", bottom: 0, itemHeight: 160,
                   inRange: { color: ["#1f1f1f", ...SEQ] }, textStyle: { color: TEXT2 }, formatter: (v: number) => valueFmt(v) },
      series: [{ type: "heatmap", data, itemStyle: { borderColor: "#191919", borderWidth: 2, borderRadius: 3 } }],
    };
  }
  return null;
}

export function Chart({ result, height = 380, onPick }: {
  result: Result; height?: number; onPick?: (dataIndex: number, seriesName: string) => void;
}) {
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!el.current) return;
    const opt = buildOption(result);
    if (!opt || result.rows.length === 0) return;
    const chart = echarts.init(el.current, undefined, { renderer: "svg" });
    chart.setOption(opt);
    if (onPick) {
      chart.on("click", (p: any) => onPick(p.dataIndex, p.seriesName));
      chart.getZr().setCursorStyle("pointer");
    }
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(el.current);
    return () => { ro.disconnect(); chart.dispose(); };
  }, [result]);
  if (result.rows.length === 0) return <div className="chart-empty" style={{ height }}>No plays match this question.</div>;
  return <div ref={el} style={{ width: "100%", height }} role="img" aria-label={`${result.measure_label} chart; the same numbers are in the table below.`} />;
}
