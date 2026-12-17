// SPDX-FileCopyrightText: (C) 2026 Intel Corporation
// SPDX-License-Identifier: Apache-2.0
'use client'

import { ArrowRight, Camera, FileText, FlaskConical, Image as ImageIcon, LoaderCircle, Mic, ShieldCheck, Square, Upload } from 'lucide-react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useEffect, useRef, useState } from 'react'
import { CameraDialog } from '@/components/camera-dialog'
import { ScanSampleButton } from '@/components/scan-sample'
import { api, type AppConfig, formatTime, LANGUAGES, type Observation, type SampleEntry, sampleKey, SOURCE_LABEL, STATUS, TONE_PILL } from '@/lib/api'
import { mediaAvailable, type Recording, recordVoice } from '@/lib/media'
import { usePerson } from '@/lib/person'
import { usePolling } from '@/lib/use-polling'

const SOURCE_ICON = { image: ImageIcon, pdf: FileText, audio: Mic }

export default function CapturePage() {
  const router = useRouter()
  const [person] = usePerson()
  const observations = usePolling(api.observations, 3000)
  const samples = usePolling(api.samples, 60000)
  const [config, setConfig] = useState<AppConfig | null>(null)
  useEffect(() => {
    api.config().then(setConfig).catch(() => {})
  }, [])

  const [sampleId, setSampleId] = useState('')
  const [sampleSource, setSampleSource] = useState<SampleEntry>('typed')
  const [language, setLanguage] = useState('auto')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [camera, setCamera] = useState(false)
  const [recording, setRecording] = useState<Recording | null>(null)
  const activeRecording = useRef<Recording | null>(null)
  const [seconds, setSeconds] = useState(0)
  const [devices, setDevices] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)

  useEffect(() => setDevices(mediaAvailable()), [])
  useEffect(() => {
    if (!recording) return
    setSeconds(0)
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => clearInterval(timer)
  }, [recording])
  // Leaving the page while recording releases the microphone.
  useEffect(() => () => activeRecording.current?.cancel(), [])

  const capture = async (file: File) => {
    setBusy(true)
    setError(null)
    try {
      const observation = await api.capture(file, { language, sampleId: sampleId.trim(), sampleSource, capturedBy: person })
      router.push(`/observations/${observation.id}`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'The upload failed')
      setBusy(false)
    }
  }

  const toggleRecording = async () => {
    setError(null)
    if (recording) {
      activeRecording.current = null
      setRecording(null)
      await capture(await recording.stop())
      return
    }
    try {
      activeRecording.current = await recordVoice()
      setRecording(activeRecording.current)
    } catch {
      setError('The microphone could not be opened. Allow microphone access for this page, or upload a recording instead.')
    }
  }

  const list = observations.data ?? []
  const open = list.filter((o) => o.status === 'review' || o.status === 'processing' || o.status === 'error')
  const sample = (samples.data ?? []).find((s) => sampleKey(s.sample_id) === sampleKey(sampleId))

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <section className="relative overflow-hidden rounded-2xl bg-gradient-to-br from-[#00285a] via-[#0068b5] to-[#00a3e0] px-8 py-8 text-white">
        <FlaskConical className="absolute top-8 right-10 hidden size-24 text-white/20 lg:block" strokeWidth={1} aria-hidden />
        <h1 className="text-2xl font-semibold">Capture a bench observation</h1>
        <p className="mt-2 max-w-2xl text-sm text-white/85">
          Photograph or scan the notebook page, or say what you see. It is read on this machine, you check and correct
          the reading, and the confirmed observation is signed and linked to its sample.
        </p>
        <div className="mt-4 flex flex-wrap gap-2 text-xs">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-white/25 bg-white/10 px-3 py-1">
            <ShieldCheck className="size-3.5" aria-hidden /> On-device · no cloud
          </span>
          {config && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-white/25 bg-white/10 px-3 py-1">
              {config.signing.provider === 'tpm'
                ? 'Signed with the TPM'
                : config.signing.provider === 'software'
                  ? 'Signed with a software key (no TPM in use)'
                  : 'Signing is not available'}
            </span>
          )}
        </div>
      </section>

      <section className="card p-5" aria-labelledby="capture-title">
        <h2 id="capture-title" className="font-semibold">
          New observation
        </h2>
        <div className="mt-3 grid gap-4 sm:grid-cols-2">
          <div>
            <label className="label" htmlFor="sample">
              Sample ID (optional)
            </label>
            <div className="flex items-center gap-2">
              <input
                id="sample"
                className="field"
                value={sampleId}
                onChange={(e) => {
                  setSampleId(e.target.value)
                  setSampleSource('typed')
                }}
                placeholder="Scan the tube label, or type the ID"
                maxLength={64}
              />
              <ScanSampleButton
                disabled={busy}
                onResult={(result) => {
                  setSampleId(result.sample_id ?? '')
                  setSampleSource('scanned')
                }}
              />
            </div>
            <p className={`mt-1 text-xs ${!sampleId.trim() ? 'text-slate-500' : sample ? 'text-emerald-700' : 'text-red-700'}`}>
              {!sampleId.trim()
                ? 'Left empty, the sample ID is looked for in the note.'
                : sample
                  ? `${sampleSource === 'scanned' ? 'Scanned' : 'Typed'} · in the registry · batch ${sample.batch_id}${sample.description ? ` · ${sample.description}` : ''}`
                  : 'This ID is not in the sample registry. It can be corrected at review.'}
            </p>
          </div>
          <div>
            <label className="label" htmlFor="language">
              Language of a voice note
            </label>
            <select id="language" className="field" value={language} onChange={(e) => setLanguage(e.target.value)}>
              {LANGUAGES.map((l) => (
                <option key={l.value} value={l.value}>
                  {l.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-3">
          <input
            ref={fileInput}
            type="file"
            className="hidden"
            accept={config?.upload.accept.join(',')}
            onChange={(e) => {
              const file = e.target.files?.[0]
              e.target.value = ''
              if (file) capture(file)
            }}
          />
          <button className="btn btn-primary" disabled={busy || !!recording} onClick={() => fileInput.current?.click()}>
            <Upload className="size-4" aria-hidden /> Upload file
          </button>
          <button className={`btn ${recording ? 'btn-danger' : 'btn-outline'}`} disabled={busy || !devices} onClick={toggleRecording}>
            {recording ? <Square className="size-4" aria-hidden /> : <Mic className="size-4" aria-hidden />}
            {recording ? `Stop and send · ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}` : 'Record voice'}
          </button>
          <button className="btn btn-outline" disabled={busy || !!recording || !devices} onClick={() => setCamera(true)}>
            <Camera className="size-4" aria-hidden /> Take photo
          </button>
          {busy && (
            <span className="inline-flex items-center gap-2 text-sm text-slate-500">
              <LoaderCircle className="size-4 animate-spin" aria-hidden /> Sending…
            </span>
          )}
        </div>
        <p className="mt-3 text-xs text-slate-500">
          Photos and scans: JPEG, PNG, WebP, BMP, TIFF or PDF{config ? ` (up to ${config.upload.max_pages} pages)` : ''}. Voice notes: WAV, MP3,
          M4A, WebM, Ogg or FLAC.{config ? ` Up to ${config.upload.max_mb} MB.` : ''}
          {!devices && ' The camera and microphone need https or localhost; uploading works everywhere.'}
        </p>
        {error && (
          <p role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
            {error}
          </p>
        )}
      </section>

      <section className="card p-5" aria-labelledby="open-title">
        <div className="flex items-center justify-between">
          <h2 id="open-title" className="font-semibold">
            Waiting for you
          </h2>
          <Link href="/history" className="text-sm font-medium text-[#0068b5] hover:underline">
            All observations
          </Link>
        </div>
        {observations.error && <p className="mt-3 text-sm text-red-600">{observations.error}</p>}
        {observations.data && open.length === 0 && <p className="mt-4 text-sm text-slate-500">Nothing to review. Capture an observation above.</p>}
        <ul className="-mx-2 mt-2">
          {open.map((o: Observation) => {
            const Icon = SOURCE_ICON[o.source_kind]
            return (
              <li key={o.id}>
                <Link href={`/observations/${o.id}`} className="flex items-center gap-3 rounded-xl px-2 py-2 hover:bg-slate-50">
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-sky-50 text-[#0068b5]">
                    <Icon className="size-4" aria-hidden />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{o.text.split('\n')[0] || o.source_name}</span>
                    <span className="block truncate text-xs text-slate-500">
                      {[SOURCE_LABEL[o.source_kind], formatTime(o.created_at), o.sample_id ? `Sample ${o.sample_id}` : 'No sample yet'].join(' · ')}
                    </span>
                  </span>
                  <span className={`rounded-full border px-2 py-0.5 text-xs font-medium ${TONE_PILL[STATUS[o.status].tone]}`}>{STATUS[o.status].label}</span>
                  <ArrowRight className="size-4 text-slate-400" aria-hidden />
                </Link>
              </li>
            )
          })}
        </ul>
      </section>

      {camera && (
        <CameraDialog
          title="Take a photo of the bench note"
          action="Use this photo"
          onClose={() => setCamera(false)}
          onPhoto={(file) => {
            setCamera(false)
            capture(file)
          }}
        />
      )}
    </div>
  )
}
