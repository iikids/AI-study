import React, { memo, useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import { RadarChart } from 'echarts/charts';
import { TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { RadarPoint } from '@/types/api';
import { useThemeStore } from '@/stores/themeStore';

echarts.use([RadarChart, TooltipComponent, CanvasRenderer]);

interface MasteryRadarChartProps {
  data: RadarPoint[];
  height?: number;
}

export const MasteryRadarChart: React.FC<MasteryRadarChartProps> = memo(
  ({ data, height = 250 }) => {
    const containerRef = useRef<HTMLDivElement>(null);
    const chartRef = useRef<echarts.ECharts | null>(null);
    const theme = useThemeStore((s) => s.theme);

    useEffect(() => {
      const el = containerRef.current;
      if (!el) return;

      const chart = echarts.init(el, undefined, { renderer: 'canvas' });
      chartRef.current = chart;

      const observer = new ResizeObserver(() => {
        chart.resize();
      });
      observer.observe(el);

      return () => {
        observer.disconnect();
        chart.dispose();
        chartRef.current = null;
      };
    }, []);

    useEffect(() => {
      const chart = chartRef.current;
      if (!chart) return;

      const safeData =
        data.length >= 3
          ? data
          : [
              ...data,
              ...Array.from({ length: Math.max(0, 3 - data.length) }, (_, idx) => ({
                dimension: `维度 ${data.length + idx + 1}`,
                score: 0,
                full_mark: 100,
              })),
            ];

      const isDark = theme === 'dark';

      chart.setOption({
        tooltip: {
          trigger: 'item',
          backgroundColor: isDark ? '#1e293b' : '#ffffff',
          borderColor: isDark ? '#334155' : '#e2e8f0',
          textStyle: { color: isDark ? '#f1f5f9' : '#0f172a', fontSize: 12 },
        },
        radar: {
          radius: '66%',
          splitNumber: 4,
          indicator: safeData.map((d) => ({
            name: d.dimension,
            min: (d.full_mark || 100) >= 2000 ? 500 : 0,
            max: d.full_mark || 100,
          })),
          axisName: {
            color: isDark ? '#cbd5e1' : '#334155',
            fontSize: 12,
            fontWeight: 500,
          },
          splitLine: {
            lineStyle: {
              color: isDark ? 'rgba(148,163,184,0.18)' : 'rgba(148,163,184,0.28)',
            },
          },
          splitArea: {
            areaStyle: {
              color: isDark
                ? ['rgba(30,41,59,0.2)', 'rgba(15,23,42,0.1)']
                : ['rgba(241,245,249,0.55)', 'rgba(255,255,255,0.4)'],
            },
          },
          axisLine: {
            lineStyle: {
              color: isDark ? 'rgba(148,163,184,0.2)' : 'rgba(148,163,184,0.32)',
            },
          },
        },
        series: [
          {
            type: 'radar',
            data: [
              {
                value: safeData.map((d) => Math.round(d.score)),
                name: '掌握度',
                symbol: 'circle',
                symbolSize: 6,
                lineStyle: {
                  width: 2,
                  color: isDark ? '#60a5fa' : '#2563eb',
                },
                itemStyle: {
                  color: isDark ? '#60a5fa' : '#2563eb',
                },
                areaStyle: {
                  color: isDark
                    ? 'rgba(59, 130, 246, 0.22)'
                    : 'rgba(37, 99, 235, 0.16)',
                },
              },
            ],
          },
        ],
      });
    }, [data, theme]);

    return <div ref={containerRef} style={{ height }} className="w-full" />;
  }
);

MasteryRadarChart.displayName = 'MasteryRadarChart';

export default MasteryRadarChart;
