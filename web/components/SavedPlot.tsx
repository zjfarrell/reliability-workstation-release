import { useEffect, useRef, useState } from 'react';
import Plotly from 'plotly.js-dist-min';

export type Plot = { data: unknown[]; layout: Record<string, unknown> };
export default function SavedPlot({ plot, label = 'Saved calculation plot' }: { plot: Plot; label?: string }) {
  const ref = useRef<HTMLDivElement>(null), [error, setError] = useState('');
  useEffect(() => {
    // Each effect owns a distinct Plotly node. A late promise from an earlier
    // render must never purge the current plot (including React Strict Mode).
    const element = document.createElement('div');
    setError('');
    ref.current!.appendChild(element);
    let mounted = true;
    let observer: ResizeObserver | undefined;
    const { width: _width, height: _height, ...layout } = plot.layout;
    void Plotly.newPlot(element, structuredClone(plot.data), { ...structuredClone(layout), autosize: true, height: 380, paper_bgcolor: 'white', plot_bgcolor: 'white', font: { family: 'Inter, system-ui, sans-serif', size: 11, color: '#526174' } }, { responsive: true, displaylogo: false, scrollZoom: false, modeBarButtonsToRemove: ['sendDataToCloud', 'sendChartToCloud'] }).then(() => {
      if (!mounted) { Plotly.purge(element); return; }
      observer = new ResizeObserver(() => {
        if (mounted && element.isConnected && element.clientWidth && element.clientHeight) {
          // A tab can hide or unmount the plot while Plotly's resize is pending.
          void Promise.resolve(Plotly.Plots.resize(element)).catch(() => {});
        }
      }); observer.observe(element);
    }).catch(e => { if (mounted) setError((e as Error).message); });
    return () => { mounted = false; observer?.disconnect(); Plotly.purge(element); element.remove(); };
  }, [plot]);
  return <div className="saved-plot">{error && <p role="alert">Plot unavailable: {error}</p>}<div ref={ref} role="figure" aria-label={label}/></div>;
}
