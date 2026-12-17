// SPDX-FileCopyrightText: (C) 2026 Intel Corporation
// SPDX-License-Identifier: Apache-2.0
'use client'

import { Activity, CircleCheck, Cpu, Gauge, MemoryStick, TriangleAlert, Zap } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, type AppConfig, formatTime, SOURCE_LABEL } from '@/lib/api'
import { usePolling } from '@/lib/use-polling'

type Point = [string, ...number[]]

interface CollectorMetrics {
  cpu_utilization?: Point[]
  gpu_utilization?: Point[]
  npu_utilization?: Point[]
  memory?: Point[]
  power?: Point[]
}

const HISTORY = 90

function Sparkline({ values, max }: { values: number[]; max: number }) {
  if (values.length < 2) return <div className="h-12" />
  const top = Math.max(max, ...values, 1)
  const points = values.map((v, i) => `${(i / (values.length - 1)) * 100},${40 - (v / top) * 38}`).join(' ')
  return (
    <svg viewBox="0 0 100 40" preserveAspectRatio="none" className="h-12 w-full" aria-hidden>
      <polyline points={points} fill="none" stroke="#0068b5" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

function HardwareCard({ label, icon: Icon, series, unit, max, detail }: {
  label: string
  icon: typeof Cpu
  series: number[]
  unit: string
  max: number
  detail?: string
}) {
  const latest = series.at(-1)
  return (
    <div className="card p-5">
      <div className="flex items-center justify-between text-sm font-medium text-slate-600">
        {label}
        <Icon className="size-4 text-[#0068b5]" aria-hidden />
      </div>
      <p className="mt-2 text-3xl font-semibold tabular-nums">
        {latest === undefined ? '—' : latest.toFixed(1)}
        <span className="ml-1 text-base font-normal text-slate-500">{unit}</span>
      </p>
      {detail && <p className="text-xs text-slate-500">{detail}</p>}
      <Sparkline values={series} max={max} />
    </div>
  )
}

const value = (points: Point[] | undefined, index = 1) => (points ?? []).slice(-HISTORY).map((p) => Number(p[index] ?? 0))
const seconds = (v: number | undefined) => (v === undefined ? '—' : `${v}s`)

export default function SystemPage() {
  const metrics = usePolling(api.metrics, 3000)
  const status = usePolling(api.status, 5000)
  const observations = usePolling(api.observations, 15000)
  const [config, setConfig] = useState<AppConfig | null>(null)
  useEffect(() => {
    api.config().then(setConfig).catch(() => {})
  }, [])

  const m = (metrics.data?.metrics ?? {}) as CollectorMetrics
  const platform = (metrics.data?.platform ?? {}) as Record<string, string>
  const memory = m.memory?.at(-1)
  const timed = (observations.data ?? []).filter((o) => o.timings.total_seconds)
  const models: Record<string, { model: string; device: string } | undefined> = {
    'audio-analyzer': config?.speech_to_text,
    ovms: config?.vision_language,
    ocr: config?.ocr,
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header>
        <p className="text-xs font-semibold tracking-[0.18em] text-[#0068b5] uppercase">Edge AI performance</p>
        <h1 className="mt-1 text-3xl font-semibold tracking-tight">System</h1>
        <p className="mt-1 text-sm text-slate-500">
          The AI services and the models they run, hardware use from the performance-tools metrics collector, and how
          long each step took per observation.
        </p>
      </header>

      <section className="card p-5" aria-labelledby="services-title">
        <h2 id="services-title" className="font-semibold">
          AI services
        </h2>
        <ul className="mt-3 divide-y divide-slate-100">
          {(status.data?.services ?? []).map((service) => (
            <li key={service.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
              {service.ready ? (
                <CircleCheck className="size-4 shrink-0 text-emerald-600" aria-label="Ready" />
              ) : (
                <TriangleAlert className="size-4 shrink-0 text-amber-600" aria-label="Not ready" />
              )}
              <span className="w-56 font-medium">{service.label}</span>
              <span className="min-w-0 flex-1 truncate text-slate-500">
                {service.id === 'signing'
                  ? config?.signing.fingerprint
                    ? `${config.signing.algorithm} · key ${config.signing.fingerprint.slice(0, 16)}…`
                    : ''
                  : models[service.id]
                    ? `${models[service.id]?.model} · ${models[service.id]?.device}`
                    : ''}
              </span>
              {!service.ready && <span className="text-xs text-amber-700">{service.error ?? 'Starting or not reachable'}</span>}
            </li>
          ))}
          {!status.data && <li className="py-2 text-sm text-slate-500">Checking…</li>}
        </ul>
        {config?.signing.provider === 'software' && (
          <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
            Observations are signed with a software key file because no TPM is in use (signing.provider is{' '}
            <code>{config.signing.configured}</code> in configs/app-config.yaml). The signature shows changes to a record,
            but the key is not protected by hardware.
          </p>
        )}
      </section>

      {metrics.data && !metrics.data.available && (
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
          The metrics collector is not reachable. Check it with <code>make status</code> (service metrics-collector).
        </p>
      )}

      {Object.keys(platform).length > 0 && (
        <section className="card flex flex-wrap gap-x-8 gap-y-2 px-5 py-4 text-sm" aria-label="Platform">
          {Object.entries(platform).map(([k, v]) => (
            <span key={k}>
              <span className="text-slate-500">{k}: </span>
              <span className="font-medium">{v}</span>
            </span>
          ))}
        </section>
      )}

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5" aria-label="Hardware">
        <HardwareCard label="CPU" icon={Cpu} series={value(m.cpu_utilization)} unit="%" max={100} />
        <HardwareCard label="GPU" icon={Gauge} series={value(m.gpu_utilization)} unit="%" max={100} />
        <HardwareCard label="NPU" icon={Activity} series={value(m.npu_utilization)} unit="%" max={100} />
        <HardwareCard
          label="Memory"
          icon={MemoryStick}
          series={value(m.memory, 4)}
          unit="%"
          max={100}
          detail={memory ? `${Number(memory[2]).toFixed(1)} of ${Number(memory[1]).toFixed(0)} GB` : undefined}
        />
        <HardwareCard label="Package power" icon={Zap} series={value(m.power)} unit="W" max={10} />
      </section>

      <section className="card overflow-x-auto p-5" aria-labelledby="timings-title">
        <h2 id="timings-title" className="font-semibold">
          AI pipeline per observation
        </h2>
        <p className="mt-1 text-xs text-slate-500">
          OCR and the vision-language model read a page at the same time. RTF = speech-to-text time ÷ audio length (below 1
          is faster than real time).
        </p>
        <table className="mt-3 w-full text-left text-sm">
          <thead className="text-xs text-slate-500">
            <tr>
              <th className="py-2 pr-4 font-medium">Observation</th>
              <th className="py-2 pr-4 font-medium">Text reading (OCR)</th>
              <th className="py-2 pr-4 font-medium">Vision-language reading</th>
              <th className="py-2 pr-4 font-medium">Speech to text</th>
              <th className="py-2 pr-4 font-medium">Lab tags</th>
              <th className="py-2 font-medium">Total</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 tabular-nums">
            {timed.map((o) => {
              const t = o.timings
              return (
                <tr key={o.id}>
                  <td className="py-2 pr-4">
                    <span className="font-medium">{SOURCE_LABEL[o.source_kind]}</span>
                    <span className="block text-xs text-slate-500">{formatTime(o.created_at)}</span>
                  </td>
                  <td className="py-2 pr-4">{seconds(t.ocr_seconds)}</td>
                  <td className="py-2 pr-4">{seconds(t.vision_seconds)}</td>
                  <td className="py-2 pr-4">{t.stt_seconds ? `${t.stt_seconds}s · RTF ${t.stt_rtf ?? '—'}` : '—'}</td>
                  <td className="py-2 pr-4">{seconds(t.tags_seconds)}</td>
                  <td className="py-2">{seconds(t.total_seconds)}</td>
                </tr>
              )
            })}
            {timed.length === 0 && (
              <tr>
                <td colSpan={6} className="py-4 text-slate-500">
                  No processed observations yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
    </div>
  )
}
