// SPDX-FileCopyrightText: (C) 2026 Intel Corporation
// SPDX-License-Identifier: Apache-2.0
'use client'

import {
  ArrowLeft,
  Ban,
  Check,
  CircleCheck,
  Download,
  LoaderCircle,
  RefreshCw,
  Save,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
  X,
} from 'lucide-react'
import Link from 'next/link'
import { useParams, useRouter } from 'next/navigation'
import { useCallback, useEffect, useState } from 'react'
import {
  api,
  type AppConfig,
  formatSize,
  formatTime,
  type HistoryEvent,
  type Observation,
  type Sample,
  type SampleEntry,
  SAMPLE_SOURCE_LABEL,
  sampleKey,
  SOURCE_LABEL,
  STATUS,
  TONE_PILL,
  type Verification,
} from '@/lib/api'
import { ScanSampleButton } from '@/components/scan-sample'
import { usePerson } from '@/lib/person'

function Original({ observation }: { observation: Observation }) {
  const base = `/api/observations/${observation.id}`
  const { sources } = observation
  // Pages are numbered through all photos and scans, in the order captured.
  const firstPage = sources.map((_, index) => 1 + sources.slice(0, index).reduce((pages, source) => pages + source.pages, 0))
  return (
    <section className="card p-4" aria-labelledby="original-title">
      <h2 id="original-title" className="font-semibold">
        {sources.length > 1 ? `Originals (${sources.length})` : 'Original'}
      </h2>
      <div className="mt-2 max-h-[75vh] space-y-5 overflow-y-auto">
        {sources.map((source, index) => (
          <div key={index}>
            <div className="flex items-center justify-between gap-3">
              <p className="min-w-0 truncate text-xs text-slate-500">
                {SOURCE_LABEL[source.kind]} · {source.name} · {formatSize(source.size)}
              </p>
              <a href={`${base}/originals/${index + 1}`} className="inline-flex shrink-0 items-center gap-1 text-xs font-medium text-[#0068b5] hover:underline">
                <Download className="size-3.5" aria-hidden /> Download
              </a>
            </div>
            {source.kind === 'audio' ? (
              <audio controls src={`${base}/originals/${index + 1}`} className="mt-2 w-full" />
            ) : (
              <div className="mt-2 space-y-3 rounded-lg bg-slate-100 p-2">
                {Array.from({ length: Math.max(source.pages, 1) }, (_, page) => (
                  <img
                    key={page}
                    // A page asked for before it was rendered is asked for again when reading ends.
                    src={`${base}/pages/${firstPage[index] + page}?s=${observation.status}`}
                    alt={`Page ${firstPage[index] + page} of the originals`}
                    className="w-full rounded bg-white"
                  />
                ))}
              </div>
            )}
            <p className="mt-1 text-[11px] break-all text-slate-500">SHA-256 {source.sha256}</p>
          </div>
        ))}
      </div>
    </section>
  )
}

function Comparison({ observation }: { observation: Observation }) {
  const comparison = observation.comparison
  if (!comparison) return null
  const differences = comparison.segments.filter((s) => !s.same).length
  return (
    <section className="card p-4" aria-labelledby="comparison-title">
      <h2 id="comparison-title" className="font-semibold">
        Two readings compared
      </h2>
      <p className="mt-1 text-xs text-slate-500">
        Text reading (OCR) and the vision-language model read the {observation.pages > 1 ? 'pages' : 'page'} separately. They agree on{' '}
        {Math.round(comparison.agreement * 100)}% of the words
        {differences ? `; check the ${differences} highlighted place${differences > 1 ? 's' : ''} against the original.` : '.'}
      </p>
      <p className="mt-3 text-sm leading-7">
        {comparison.segments.map((segment, i) =>
          segment.same ? (
            <span key={i}>{segment.vision} </span>
          ) : (
            <span key={i} className="mx-0.5 inline-flex items-baseline gap-1 rounded-md border border-amber-300 bg-amber-50 px-1.5">
              <span className="font-medium text-amber-900">{segment.vision || '∅'}</span>
              <span className="text-xs text-amber-700">OCR: {segment.ocr || '∅'}</span>
            </span>
          ),
        )}
      </p>
      {observation.readings.ocr?.confidence != null && (
        <p className="mt-2 text-xs text-slate-500">OCR confidence {Math.round(observation.readings.ocr.confidence * 100)}%</p>
      )}
    </section>
  )
}

/** What speech to text heard, shown when the observation also has photos or scans. */
function VoiceTranscript({ observation }: { observation: Observation }) {
  const spoken = observation.readings.speech_to_text
  if (!spoken || observation.sources.every((source) => source.kind === 'audio')) return null
  return (
    <section className="card p-4" aria-labelledby="spoken-title">
      <h2 id="spoken-title" className="font-semibold">
        Voice note transcript
      </h2>
      <p className="mt-1 text-xs text-slate-500">
        What speech to text heard. It is part of the observation text below, with what was written, in the order captured.
      </p>
      <p className="mt-3 text-sm leading-7 whitespace-pre-wrap">{spoken.text || 'Nothing was heard.'}</p>
    </section>
  )
}

function describe(event: HistoryEvent): string {
  const d = event.details
  switch (event.action) {
    case 'captured': {
      // Before an observation could hold several files, the event named one `file`.
      const names = Array.isArray(d.files) ? d.files.map((file) => String((file as { name?: unknown }).name ?? '')) : [String(d.file ?? '')]
      return `Captured ${names.join(', ')}`
    }
    case 'extracted':
      return `Read by the AI models${d.sample_id ? `; proposed sample ${String(d.sample_id)}` : ''}`
    case 'edited':
      return `Changed ${Object.keys(d)
        .filter((k) => k !== 'sample_source')
        .map((k) => (k === 'sample_id' ? 'sample' : k))
        .join(', ') || 'how the sample ID was entered'}`
    case 'tags suggested':
      return 'Asked for the tags to be suggested again'
    case 'approved':
      return `Approved and signed (${String(d.signed_with ?? '')})`
    case 'rejected':
      return `Rejected: ${String(d.reason ?? '')}`
    default:
      return event.action
  }
}

function History({ events }: { events: HistoryEvent[] }) {
  return (
    <section className="card p-4" aria-labelledby="history-title">
      <h2 id="history-title" className="font-semibold">
        Review history
      </h2>
      <ol className="mt-2 space-y-2">
        {events.map((event, i) => (
          <li key={i} className="text-sm">
            <p>{describe(event)}</p>
            <p className="text-xs text-slate-500">
              {event.actor} · {formatTime(event.at)}
            </p>
            {event.action === 'edited' &&
              Object.entries(event.details).map(([field, change]) => {
                const { from, to } = change as { from: unknown; to: unknown }
                const show = (v: unknown) => (typeof v === 'string' ? v : JSON.stringify(v))
                return (
                  <p key={field} className="mt-1 rounded bg-slate-50 px-2 py-1 text-xs text-slate-600">
                    <span className="text-red-700 line-through">{show(from)}</span> → <span className="text-emerald-700">{show(to)}</span>
                  </p>
                )
              })}
          </li>
        ))}
      </ol>
    </section>
  )
}

function SignaturePanel({ observation }: { observation: Observation }) {
  const [verification, setVerification] = useState<Verification | null>(null)
  const [error, setError] = useState<string | null>(null)
  const check = useCallback(() => {
    setVerification(null)
    api.verification(observation.id).then(setVerification).catch((e) => setError(e instanceof Error ? e.message : 'Verification failed'))
  }, [observation.id])
  useEffect(check, [check])

  const tpm = observation.signature_provider === 'tpm'
  return (
    <section className="card p-4" aria-labelledby="signature-title">
      <div className="flex items-center justify-between">
        <h2 id="signature-title" className="font-semibold">
          Signature
        </h2>
        <button className="btn btn-outline" onClick={check}>
          <RefreshCw className="size-3.5" aria-hidden /> Verify again
        </button>
      </div>
      <p className="mt-1 text-sm">
        Approved by <span className="font-medium">{observation.reviewed_by}</span> on {formatTime(observation.approved_at)}.
      </p>
      <p className={`mt-1 text-xs ${tpm ? 'text-slate-500' : 'text-amber-700'}`}>
        {tpm
          ? `Signed with the key held in this machine's TPM (${observation.signature_algorithm}).`
          : `Signed with a software key file, not a TPM (${observation.signature_algorithm}): it shows changes, but is not bound to hardware.`}
      </p>

      {error && <p className="mt-3 text-sm text-red-600">{error}</p>}
      {!verification && !error && <p className="mt-3 text-sm text-slate-500">Verifying…</p>}
      {verification && (
        <>
          <p
            role="status"
            className={`mt-3 flex items-center gap-2 rounded-lg border px-3 py-2 text-sm font-medium ${
              verification.ok ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-red-200 bg-red-50 text-red-800'
            }`}
          >
            {verification.ok ? <ShieldCheck className="size-4" aria-hidden /> : <ShieldAlert className="size-4" aria-hidden />}
            {verification.ok ? 'The record is exactly as it was signed' : 'The record does not match what was signed'}
          </p>
          <ul className="mt-2 space-y-1">
            {verification.checks.map((c) => (
              <li key={c.name} className="flex items-start gap-2 text-xs">
                {c.ok ? <Check className="mt-0.5 size-3.5 shrink-0 text-emerald-600" aria-hidden /> : <X className="mt-0.5 size-3.5 shrink-0 text-red-600" aria-hidden />}
                <span className={c.ok ? 'text-slate-600' : 'font-medium text-red-700'}>
                  {c.detail}
                  {c.ok ? '' : ': FAILED'}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
      <a href={`/api/observations/${observation.id}/record`} download={`observation-${observation.id.slice(0, 8)}.json`} className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-[#0068b5] hover:underline">
        <Download className="size-3.5" aria-hidden /> Signed record (JSON)
      </a>
    </section>
  )
}

export default function ObservationPage() {
  const { id } = useParams<{ id: string }>()
  const router = useRouter()
  const [person, setPerson] = usePerson()
  const [observation, setObservation] = useState<Observation | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [config, setConfig] = useState<AppConfig | null>(null)
  const [samples, setSamples] = useState<Sample[]>([])

  // The reviewer's working copy; the observation holds what is saved.
  const [text, setText] = useState('')
  const [tags, setTags] = useState<Record<string, string>>({})
  const [sampleId, setSampleId] = useState('')
  const [sampleSource, setSampleSource] = useState<SampleEntry>('typed')
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState('')

  const show = useCallback((next: Observation) => {
    setObservation(next)
    setText(next.text)
    setTags(next.tags)
    setSampleId(next.sample_id ?? '')
    setSampleSource('typed')
  }, [])

  useEffect(() => {
    api.config().then(setConfig).catch(() => {})
    api.samples().then(setSamples).catch(() => {})
  }, [])

  // Load, and while the AI is still reading, look again every 2 s.
  const processing = !observation || observation.status === 'processing'
  useEffect(() => {
    if (!processing) return
    let cancelled = false
    const load = () =>
      api
        .observation(id)
        .then((next) => !cancelled && show(next))
        .catch((e) => !cancelled && setLoadError(e instanceof Error ? e.message : 'Not found'))
    load()
    const timer = setInterval(load, 2000)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [id, processing, show])

  if (loadError) {
    return (
      <div className="mx-auto max-w-3xl">
        <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{loadError}</p>
        <Link href="/" className="mt-3 inline-flex items-center gap-1 text-sm font-medium text-[#0068b5] hover:underline">
          <ArrowLeft className="size-4" aria-hidden /> Back to capture
        </Link>
      </div>
    )
  }
  if (!observation) return <p className="text-sm text-slate-500">Loading…</p>

  const inReview = observation.status === 'review'
  const hasPages = observation.sources.some((source) => source.kind !== 'audio')
  const hasVoice = observation.sources.some((source) => source.kind === 'audio')
  const sample = samples.find((s) => sampleKey(s.sample_id) === sampleKey(sampleId))
  const sampleChanged = sampleId !== (observation.sample_id ?? '')
  // A scan of the ID already there confirms it, which is saved too.
  const sampleEntry = sampleChanged || sampleSource === 'scanned' ? sampleSource : observation.sample_source
  const dirty =
    text !== observation.text ||
    JSON.stringify(tags) !== JSON.stringify(observation.tags) ||
    sampleChanged ||
    sampleEntry !== observation.sample_source
  const blockers = [
    !person.trim() && 'enter your name',
    !text.trim() && 'the observation has no text',
    !sample && 'link it to a sample ID from the registry',
    config && !config.signing.ready && 'signing is not available on this machine',
  ].filter(Boolean) as string[]

  const run = async (name: string, action: () => Promise<Observation | void>) => {
    setBusy(name)
    setError(null)
    try {
      const next = await action()
      if (next) show(next)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'The request failed')
    } finally {
      setBusy(null)
    }
  }
  const save = () => api.edit(observation.id, { reviewer: person.trim(), text, tags, sample_id: sampleId, sample_source: sampleSource })
  /** Tags are suggested for, and approval signs, what is saved: unsaved corrections go first. */
  const afterSaving = (action: () => Promise<Observation>) => async () => {
    if (dirty) await save()
    return action()
  }

  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <header className="flex flex-wrap items-center gap-3">
        <Link href="/" className="rounded-md p-1.5 text-slate-500 hover:bg-slate-200" aria-label="Back to capture">
          <ArrowLeft className="size-5" />
        </Link>
        <h1 className="text-2xl font-semibold tracking-tight">{inReview ? 'Review observation' : 'Observation'}</h1>
        <span className={`rounded-full border px-2 py-0.5 text-xs font-medium ${TONE_PILL[STATUS[observation.status].tone]}`}>
          {STATUS[observation.status].label}
        </span>
        <span className="text-sm text-slate-500">Captured {formatTime(observation.created_at)}</span>
      </header>

      {observation.status === 'processing' && (
        <p role="status" className="flex items-center gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-sm text-sky-800">
          <LoaderCircle className="size-4 animate-spin" aria-hidden />
          {hasPages && hasVoice
            ? 'Reading the pages and transcribing the voice note…'
            : hasVoice
              ? 'Transcribing the voice note…'
              : 'Reading the page with OCR and the vision-language model…'}
        </p>
      )}
      {observation.status === 'error' && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
          <p className="flex items-center gap-2 font-medium">
            <TriangleAlert className="size-4" aria-hidden /> {observation.error}
          </p>
          <p className="mt-1 text-red-700">The originals are stored. Check the AI services on the System page, then process it again.</p>
        </div>
      )}
      {observation.warnings.map((warning) => (
        <p key={warning} className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden /> {warning}
        </p>
      ))}
      {error && (
        <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </p>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-4">
          <Original observation={observation} />
          {observation.history && <History events={observation.history} />}
        </div>

        <div className="space-y-4">
          <Comparison observation={observation} />
          <VoiceTranscript observation={observation} />

          {observation.status !== 'processing' && observation.status !== 'error' && (
            <section className="card space-y-4 p-4" aria-labelledby="record-title">
              <h2 id="record-title" className="font-semibold">
                {inReview ? 'Check and correct' : 'Observation record'}
              </h2>

              <div>
                <label className="label" htmlFor="text">
                  Observation text
                </label>
                <textarea id="text" className="field min-h-36 font-mono" value={text} onChange={(e) => setText(e.target.value)} readOnly={!inReview} maxLength={20000} />
              </div>

              <div>
                <div className="flex items-center justify-between">
                  <span className="label">Lab tags</span>
                  {inReview && (
                    <button
                      className="mb-1 inline-flex items-center gap-1 text-xs font-medium text-[#0068b5] hover:underline disabled:opacity-50"
                      disabled={!!busy || !person.trim() || !text.trim()}
                      onClick={() => run('tags', afterSaving(() => api.suggestTags(observation.id, person.trim())))}
                    >
                      {busy === 'tags' ? <LoaderCircle className="size-3.5 animate-spin" aria-hidden /> : <Sparkles className="size-3.5" aria-hidden />}
                      Suggest from the text
                    </button>
                  )}
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  {Object.entries(config?.tags ?? {}).map(([category, entry]) => (
                    <label key={category} className="text-xs text-slate-600" title={entry.description}>
                      {category}
                      <select
                        className="field mt-0.5"
                        value={tags[category] ?? ''}
                        disabled={!inReview}
                        onChange={(e) => {
                          const { [category]: _, ...rest } = tags
                          setTags(e.target.value ? { ...rest, [category]: e.target.value } : rest)
                        }}
                      >
                        <option value="">—</option>
                        {entry.values.map((value) => (
                          <option key={value}>{value}</option>
                        ))}
                      </select>
                    </label>
                  ))}
                </div>
              </div>

              <div>
                <label className="label" htmlFor="sample-id">
                  Sample ID
                </label>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    id="sample-id"
                    className="field max-w-48"
                    value={sampleId}
                    onChange={(e) => {
                      setSampleId(e.target.value)
                      setSampleSource('typed')
                    }}
                    readOnly={!inReview}
                    maxLength={64}
                  />
                  {inReview && (
                    <ScanSampleButton
                      disabled={!!busy}
                      onResult={(result) => {
                        setSampleId(result.sample_id ?? '')
                        setSampleSource('scanned')
                      }}
                    />
                  )}
                  {inReview ? (
                    sample ? (
                      <span className="inline-flex items-center gap-1 text-sm text-emerald-700">
                        <CircleCheck className="size-4" aria-hidden /> In the registry · batch {sample.batch_id}
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-sm text-red-700">
                        <TriangleAlert className="size-4" aria-hidden /> {sampleId ? 'Not in the sample registry' : 'No sample ID found'}
                      </span>
                    )
                  ) : (
                    observation.batch_id && <span className="text-sm text-slate-600">batch {observation.batch_id}</span>
                  )}
                </div>
                {sample?.description && <p className="mt-1 text-xs text-slate-500">{sample.description}</p>}
                {sampleId && sampleEntry && <p className="mt-1 text-xs text-slate-500">{SAMPLE_SOURCE_LABEL[sampleEntry]}</p>}
                {inReview && !sample && observation.sample_suggestions.length > 0 && (
                  <p className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-600">
                    Did you mean
                    {observation.sample_suggestions.map((suggestion) => (
                      <button key={suggestion} className="rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 font-medium text-sky-800 hover:bg-sky-100" onClick={() => setSampleId(suggestion)}>
                        {suggestion}
                      </button>
                    ))}
                  </p>
                )}
              </div>

              {inReview && (
                <div className="border-t border-slate-200 pt-4">
                  <label className="label" htmlFor="reviewer">
                    Reviewed by
                  </label>
                  <input
                    id="reviewer"
                    className="field mb-4 max-w-64"
                    value={person}
                    onChange={(e) => setPerson(e.target.value)}
                    maxLength={100}
                    placeholder="Your name"
                    autoComplete="name"
                  />
                  {rejecting ? (
                    <div className="space-y-2">
                      <label className="label" htmlFor="reason">
                        Why is this observation rejected?
                      </label>
                      <input id="reason" className="field" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} placeholder="For example: wrong page, not readable" />
                      <div className="flex justify-end gap-2">
                        <button className="btn btn-outline" onClick={() => setRejecting(false)}>
                          Cancel
                        </button>
                        <button
                          className="btn btn-danger"
                          disabled={!!busy || !reason.trim() || !person.trim()}
                          onClick={() => run('reject', () => api.reject(observation.id, person.trim(), reason.trim()))}
                        >
                          <Ban className="size-4" aria-hidden /> Reject
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="flex flex-wrap items-center justify-end gap-2">
                      <button className="btn btn-outline mr-auto" disabled={!!busy} onClick={() => setRejecting(true)}>
                        <Ban className="size-4" aria-hidden /> Reject
                      </button>
                      <button className="btn btn-outline" disabled={!!busy || !dirty || !person.trim()} onClick={() => run('save', save)}>
                        <Save className="size-4" aria-hidden /> Save draft
                      </button>
                      <button
                        className="btn btn-primary"
                        disabled={!!busy || blockers.length > 0}
                        onClick={() => run('approve', afterSaving(() => api.approve(observation.id, person.trim())))}
                      >
                        {busy === 'approve' ? <LoaderCircle className="size-4 animate-spin" aria-hidden /> : <ShieldCheck className="size-4" aria-hidden />}
                        Approve and sign
                      </button>
                    </div>
                  )}
                  {!rejecting && blockers.length > 0 && <p className="mt-2 text-right text-xs text-slate-500">To approve: {blockers.join('; ')}.</p>}
                  {!rejecting && blockers.length === 0 && (
                    <p className="mt-2 text-right text-xs text-slate-500">
                      Signing as {person.trim()} with {config?.signing.provider === 'tpm' ? 'the TPM' : 'a software key'}. A confirmed observation cannot be changed.
                    </p>
                  )}
                </div>
              )}
            </section>
          )}

          {observation.status === 'approved' && <SignaturePanel observation={observation} />}

          {(observation.status === 'error' || observation.status === 'rejected') && (
            <div className="flex justify-end gap-2">
              <button
                className="btn btn-outline"
                disabled={!!busy}
                onClick={() => {
                  if (window.confirm('Delete this observation and its original files?')) {
                    run('delete', async () => {
                      await api.remove(observation.id)
                      router.push('/')
                    })
                  }
                }}
              >
                <X className="size-4" aria-hidden /> Delete
              </button>
              {observation.status === 'error' && (
                <button className="btn btn-primary" disabled={!!busy} onClick={() => run('process', () => api.processAgain(observation.id))}>
                  <RefreshCw className="size-4" aria-hidden /> Process again
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
