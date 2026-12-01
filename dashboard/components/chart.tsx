"use client";

import { useEffect, useRef } from "react";

type Option = any;

/** Lazily initialised ECharts canvas. `option` should be memoised by the caller. */
export function EChart({ option, height = 320, label }: { option: Option; height?: number; label: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let disposed = false;
    let chart: any = null;
    let ro: ResizeObserver | null = null;
    const start = () =>
      import("@/lib/echarts").then(({ echarts }) => {
        if (disposed || !ref.current) return;
        chart = echarts.init(ref.current, "mirage", { renderer: "canvas" });
        chart.setOption({ animationDuration: 400, ...option });
        ro = new ResizeObserver(() => chart?.resize());
        ro.observe(ref.current);
      });
    // charts are secondary to the text: initialise them once the main thread is idle
    const w = window as Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number; cancelIdleCallback?: (h: number) => void };
    const handle = w.requestIdleCallback ? w.requestIdleCallback(start, { timeout: 1200 }) : window.setTimeout(start, 50);
    return () => {
      if (w.cancelIdleCallback) w.cancelIdleCallback(handle);
      else window.clearTimeout(handle);
      disposed = true;
      ro?.disconnect();
      chart?.dispose();
    };
  }, [option]);
  return <div ref={ref} style={{ height }} className="w-full" role="img" aria-label={label} />;
}
