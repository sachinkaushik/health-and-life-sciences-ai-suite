// SPDX-FileCopyrightText: (C) 2026 Intel Corporation
// SPDX-License-Identifier: Apache-2.0
'use client'

import { FileText, Image as ImageIcon, Mic, ShieldAlert, ShieldCheck } from 'lucide-react'
import Link from 'next/link'
import { useEffect, useState } from 'react'
import { api, formatTime, type ObservationStatus, SOURCE_LABEL, STATUS, TONE_PILL } from '@/lib/api'
import { usePolling } from '@/lib/use-polling'

const SOURCE_ICON = { image: ImageIcon, pdf: FileText, audio: Mic }

export default function HistoryPage() {
  const [status, setStatus] = useState<ObservationStatus | ''>('')
  const [sampleId, setSampleId] = useState('')
  const [date, setDate] = useState('')
  const observations = usePolling(() => api.observations({ status, sample_id: sampleId.trim() }), 5000)
  // A changed filter applies at once, not at the next poll.
  const { reload } = observations
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(reload, [status, sampleId])
  // The day is in the browser's time zone; the API filters by status and sample.
  const list = (observations.data ?? []).filter((o) => !date || new Date(o.created_at).toLocaleDateString('en-CA') === date)
  const failed = list.filter((o) => o.status === 'approved' && o.verified === false).length

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header>
        <p className="text-xs font-semibold tracking-[0.18em] text-[#0068b5] uppercase">Evidence store</p>
        <h1 className="mt-1 text-3xl font-semibold tracking-tight">Observations</h1>
        <p className="mt-1 text-sm text-slate-500">
          Every captured observation with its original file, review history and, once confirmed, its signature. Each
          signature is checked again when this page loads.
        </p>
      </header>

      {failed > 0 && (
        <p role="alert" className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm font-medium text-red-800">
          <ShieldAlert className="size-4" aria-hidden />
          {failed} confirmed observation{failed > 1 ? 's do' : ' does'} not match what was signed. Open {failed > 1 ? 'them' : 'it'} to see what changed.
        </p>
      )}

      <section className="card flex flex-wrap items-end gap-4 p-4" aria-label="Filters">
        <label className="text-xs font-semibold text-slate-600">
          Status
          <select className="field mt-1 w-44" value={status} onChange={(e) => setStatus(e.target.value as ObservationStatus | '')}>
            <option value="">All</option>
            {Object.entries(STATUS).map(([value, { label }]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="text-xs font-semibold text-slate-600">
          Sample ID
          <input className="field mt-1 block w-44" value={sampleId} onChange={(e) => setSampleId(e.target.value)} placeholder="For example S-12" maxLength={64} />
        </label>
        <label className="text-xs font-semibold text-slate-600">
          Captured on
          <input type="date" className="field mt-1 w-44" value={date} onChange={(e) => setDate(e.target.value)} />
        </label>
        <span className="ml-auto text-sm text-slate-500">{observations.data ? `${list.length} observation${list.length === 1 ? '' : 's'}` : 'Loading…'}</span>
      </section>

      <section className="card overflow-x-auto p-2">
        {observations.error && <p className="p-3 text-sm text-red-600">{observations.error}</p>}
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-slate-500">
            <tr>
              <th className="px-3 py-2 font-medium">Observation</th>
              <th className="px-3 py-2 font-medium">Sample</th>
              <th className="px-3 py-2 font-medium">Batch</th>
              <th className="px-3 py-2 font-medium">Status</th>
              <th className="px-3 py-2 font-medium">Reviewed by</th>
              <th className="px-3 py-2 font-medium">Signature</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {list.map((o) => {
              const Icon = SOURCE_ICON[o.source_kind]
              return (
                <tr key={o.id} className="hover:bg-slate-50">
                  <td className="max-w-md px-3 py-2">
                    <Link href={`/observations/${o.id}`} className="flex items-center gap-3">
                      <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-sky-50 text-[#0068b5]">
                        <Icon className="size-4" aria-hidden />
                      </span>
                      <span className="min-w-0">
                        <span className="block truncate font-medium text-[#0068b5] hover:underline">{o.text.split('\n')[0] || o.source_name}</span>
                        <span className="block truncate text-xs text-slate-500">
                          {SOURCE_LABEL[o.source_kind]} · {formatTime(o.created_at)}
                        </span>
                      </span>
                    </Link>
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    {o.sample_id ?? '—'}
                    {o.sample_id && !o.sample_valid && <span className="ml-1 text-xs text-red-700">not in registry</span>}
                  </td>
                  <td className="px-3 py-2">{o.batch_id ?? '—'}</td>
                  <td className="px-3 py-2">
                    <span className={`rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap ${TONE_PILL[STATUS[o.status].tone]}`}>{STATUS[o.status].label}</span>
                  </td>
                  <td className="px-3 py-2">
                    {o.reviewed_by ?? '—'}
                    {o.approved_at && <span className="block text-xs whitespace-nowrap text-slate-500">{formatTime(o.approved_at)}</span>}
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    {o.status !== 'approved' ? (
                      <span className="text-slate-400">Not signed</span>
                    ) : o.verified ? (
                      <span className="inline-flex items-center gap-1 text-emerald-700">
                        <ShieldCheck className="size-4" aria-hidden /> Verified · {o.signature_provider === 'tpm' ? 'TPM' : 'software key'}
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 font-medium text-red-700">
                        <ShieldAlert className="size-4" aria-hidden /> Does not verify
                      </span>
                    )}
                  </td>
                </tr>
              )
            })}
            {observations.data && list.length === 0 && (
              <tr>
                <td colSpan={6} className="px-3 py-6 text-slate-500">
                  No observations match.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
    </div>
  )
}
