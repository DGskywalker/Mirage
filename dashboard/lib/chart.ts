// Small helpers for ECharts options (client side).
type Any = any;

export const GRID = { left: 56, right: 20, top: 36, bottom: 40, containLabel: false };

/** Error-bar custom series. data rows: [categoryIndex, lo, hi]. */
export function errorBars(data: [number, number, number][], horizontal: boolean, color = "#e6edf3"): Any {
  return {
    type: "custom",
    name: "95% CI",
    z: 10,
    tooltip: { show: false },
    data,
    encode: horizontal ? { y: 0, x: [1, 2] } : { x: 0, y: [1, 2] },
    renderItem: (_p: Any, api: Any) => {
      const c = api.value(0), lo = api.value(1), hi = api.value(2);
      const a = horizontal ? api.coord([lo, c]) : api.coord([c, lo]);
      const b = horizontal ? api.coord([hi, c]) : api.coord([c, hi]);
      const w = horizontal ? api.size([0, 1])[1] * 0.18 : api.size([1, 0])[0] * 0.18;
      const style = { stroke: color, lineWidth: 1.5 };
      const cap = (p: number[]) =>
        horizontal
          ? { type: "line", shape: { x1: p[0], y1: p[1] - w, x2: p[0], y2: p[1] + w }, style }
          : { type: "line", shape: { x1: p[0] - w, y1: p[1], x2: p[0] + w, y2: p[1] }, style };
      return {
        type: "group",
        children: [{ type: "line", shape: { x1: a[0], y1: a[1], x2: b[0], y2: b[1] }, style }, cap(a), cap(b)],
      };
    },
  };
}

export function logSpaced(n: number, k = 60): number[] {
  const out = new Set<number>();
  for (let i = 0; i < k; i++) out.add(Math.max(1, Math.round(Math.exp((Math.log(n) * i) / (k - 1)))));
  return [...out].filter((x) => x <= n).sort((a, b) => a - b);
}
