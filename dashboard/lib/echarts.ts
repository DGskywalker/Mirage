// Tree-shaken ECharts build, loaded lazily by <EChart/> so charts never block first paint.
import * as echarts from "echarts/core";
import { BarChart, BoxplotChart, CustomChart, HeatmapChart, LineChart, ScatterChart } from "echarts/charts";
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  TooltipComponent,
  VisualMapComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";

echarts.use([
  BarChart, BoxplotChart, CustomChart, HeatmapChart, LineChart, ScatterChart,
  DataZoomComponent, GridComponent, LegendComponent, MarkAreaComponent, MarkLineComponent,
  TooltipComponent, VisualMapComponent, CanvasRenderer,
]);

const axis = {
  axisLine: { lineStyle: { color: "#2a3441" } },
  axisTick: { lineStyle: { color: "#2a3441" } },
  axisLabel: { color: "#8b98a9", fontFamily: "ui-monospace, Menlo, monospace", fontSize: 11 },
  splitLine: { lineStyle: { color: "#1a222d" } },
  nameTextStyle: { color: "#8b98a9", fontSize: 11 },
};

echarts.registerTheme("mirage", {
  backgroundColor: "transparent",
  textStyle: { color: "#c9d4e0", fontFamily: "Inter, ui-sans-serif, system-ui, sans-serif" },
  color: ["#22d3ee", "#60a5fa", "#a78bfa", "#f59e0b", "#f472b6", "#34d399", "#f87171"],
  categoryAxis: axis,
  valueAxis: axis,
  logAxis: axis,
  legend: { textStyle: { color: "#a9b6c6", fontSize: 11 }, itemWidth: 14, itemHeight: 8 },
  tooltip: {
    backgroundColor: "#0f1620",
    borderColor: "#2a3441",
    textStyle: { color: "#e6edf3", fontSize: 12 },
  },
});

export { echarts };
