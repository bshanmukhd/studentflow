import { BarChart, LineChart } from 'echarts/charts'
import { AriaComponent, GridComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { SVGRenderer } from 'echarts/renderers'
import ReactEChartsCore from 'echarts-for-react/lib/core'
import { useMemo } from 'react'
import { useDark } from '../lib/useDark'

echarts.use([BarChart, LineChart, GridComponent, TooltipComponent, AriaComponent, SVGRenderer])

/** Theme tokens read from the CSS variables, so charts follow light/dark and the accent colour. */
export function useChartTheme() {
  const dark = useDark()
  return useMemo(() => {
    const cs = getComputedStyle(document.documentElement)
    const v = (n: string) => cs.getPropertyValue(n).trim()
    return { dark, text: v('--text'), muted: v('--muted'), line: v('--border'), accent: v('--accent'), surface: v('--surface'), warn: v('--warn') }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dark])
}

export type ChartClick = { dataIndex: number; name: string; value: unknown }

type Props = {
  option: echarts.EChartsCoreOption
  height: number
  ariaLabel: string
  onClick?: (p: ChartClick) => void
}

export function Chart({ option, height, ariaLabel, onClick }: Props) {
  const th = useChartTheme()
  const full = useMemo(
    () => ({
      animationDuration: 250,
      textStyle: { color: th.muted, fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif' },
      aria: { enabled: true, label: { description: ariaLabel } },
      tooltip: {
        confine: true,
        backgroundColor: th.surface,
        borderColor: th.line,
        textStyle: { color: th.text, fontSize: 12 },
        extraCssText: 'box-shadow: 0 4px 16px rgba(0,0,0,.12); border-radius: 8px;',
      },
      ...option,
    }),
    [option, th, ariaLabel],
  )
  return (
    <div style={{ cursor: onClick ? 'pointer' : undefined }}>
      <ReactEChartsCore
        echarts={echarts}
        option={full}
        notMerge
        style={{ height, width: '100%' }}
        opts={{ renderer: 'svg' }}
        onEvents={onClick ? { click: (p: ChartClick) => onClick(p) } : undefined}
      />
    </div>
  )
}

/** Recessive axis styling shared by all charts. */
export function axisStyle(th: ReturnType<typeof useChartTheme>) {
  return {
    axisLine: { lineStyle: { color: th.line } },
    axisTick: { show: false },
    axisLabel: { color: th.muted, fontSize: 12 },
    splitLine: { lineStyle: { color: th.line, opacity: 0.6 } },
  }
}
