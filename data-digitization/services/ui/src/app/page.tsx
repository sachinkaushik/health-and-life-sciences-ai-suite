// SPDX-FileCopyrightText: (C) 2026 Intel Corporation
// SPDX-License-Identifier: Apache-2.0
'use client'

import { ArrowRight, Camera, FileText, FlaskConical, LoaderCircle, Mic, ScanText, ShieldCheck, Square, Upload, X } from 'lucide-react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useEffect, useRef, useState } from 'react'
import { CameraDialog } from '@/components/camera-dialog'
import { ScanSampleButton } from '@/components/scan-sample'
import { SourceIcon } from '@/components/source-icon'
import { api, type AppConfig, formatSize, formatTime, LANGUAGES, type Observation, type SampleEntry, sampleKey, sourceSummary, STATUS, TONE_PILL } from '@/lib/api'
import { type CaptureDevices, captureDevices, mediaAvailable, type Recording, recordVoice } from '@/lib/media'
import { usePerson } from '@/lib/person'
import { usePolling } from '@/lib/use-polling'

/** How the person captures: with this computer's camera and microphone, or from files. */
type Mode = 'device' | 'upload'

/** A photo, scan or voice note waiting to be sent as part of the next observation. */
interface Item {
  id: number
  file: File
  url: string
}

const clock = (seconds: number) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`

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
  const [devices, setDevices] = useState<CaptureDevices | null>(null)
  const [supported, setSupported] = useState(true)
  const [mode, setMode] = useState<Mode | null>(null)
  const [items, setItems] = useState<Item[]>([])
  const itemsRef = useRef<Item[]>([])
  itemsRef.current = items
  const nextId = useRef(0)
  const fileInput = useRef<HTMLInputElement>(null)

  useEffect(() => {
    let cancelled = false
    setSupported(mediaAvailable())
    const detect = () =>
      captureDevices().then((found) => {
        if (cancelled) return
        setDevices(found)
        // The first answer picks the way to capture; after that the choice is the person's.
        setMode((current) => current ?? (found.camera || found.microphone ? 'device' : 'upload'))
      })
    detect()
    const media = mediaAvailable() ? navigator.mediaDevices : null
    media?.addEventListener('devicechange', detect)
    return () => {
      cancelled = true
      media?.removeEventListener('devicechange', detect)
    }
  }, [])
  useEffect(() => {
    if (!recording) return
    setSeconds(0)
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => clearInterval(timer)
  }, [recording])
  // Leaving the page releases the microphone and the previews.
  useEffect(
    () => () => {
      activeRecording.current?.cancel()
      itemsRef.current.forEach((item) => URL.revokeObjectURL(item.url))
    },
    [],
  )

  const maxFiles = config?.upload.max_files ?? 10
  const hasDevices = !!devices && (devices.camera || devices.microphone)
  // A camera or microphone that was unplugged leaves only the files.
  const active: Mode | null = mode === 'device' && !hasDevices ? 'upload' : mode
  const full = items.length >= maxFiles
  const totalBytes = items.reduce((sum, item) => sum + item.file.size, 0)
  const tooLarge = !!config && totalBytes > config.upload.max_mb * 1024 * 1024

  const add = (files: File[]) => {
    setError(files.length > maxFiles - items.length ? `One observation holds at most ${maxFiles} files; the rest were left out.` : null)
    const added = files.map((file) => ({ id: nextId.current++, file, url: URL.createObjectURL(file) }))
    setItems((current) => [...current, ...added].slice(0, maxFiles))
  }

  const remove = (item: Item) => {
    URL.revokeObjectURL(item.url)
    setItems((current) => current.filter((other) => other.id !== item.id))
  }

  const send = async () => {
    setBusy(true)
    setError(null)
    try {
      const observation = await api.capture(
        items.map((item) => item.file),
        { language, sampleId: sampleId.trim(), sampleSource, capturedBy: person },
      )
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
      add([await recording.stop()])
      return
    }
    try {
      activeRecording.current = await recordVoice()
      setRecording(activeRecording.current)
    } catch {
      setError('The microphone could not be opened. Allow microphone access for this page, or choose File upload.')
    }
  }

  const deviceHint = !devices
    ? 'Checking this computer…'
    : !supported
      ? 'Not available: the browser allows the camera and microphone only on https or localhost.'
      : devices.camera && devices.microphone
        ? 'Take photos and record a voice note. Use both for one observation if you like.'
        : devices.camera
          ? 'A camera was found, but no microphone.'
          : devices.microphone
            ? 'A microphone was found, but no camera.'
            : 'Not available: no camera or microphone was found on this computer.'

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

        <fieldset className="mt-5">
          <legend className="label">Capture with</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className={`rounded-xl border p-4 ${active === 'device' ? 'border-[#0068b5] bg-sky-50/60' : 'border-slate-200'}`}>
              <label className={`flex items-start gap-2 ${hasDevices ? 'cursor-pointer' : 'cursor-not-allowed'}`}>
                <input
                  type="radio"
                  name="capture-with"
                  className="mt-1"
                  checked={active === 'device'}
                  disabled={!hasDevices || busy}
                  onChange={() => setMode('device')}
                />
                <span>
                  <span className={`block text-sm font-medium ${hasDevices ? '' : 'text-slate-400'}`}>Camera and microphone</span>
                  <span className="block text-xs text-slate-500">{deviceHint}</span>
                </span>
              </label>
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  className={`btn ${recording ? 'btn-danger' : 'btn-outline'}`}
                  disabled={busy || (!recording && (active !== 'device' || !devices?.microphone || full))}
                  onClick={toggleRecording}
                >
                  {recording ? <Square className="size-4" aria-hidden /> : <Mic className="size-4" aria-hidden />}
                  {recording ? `Stop recording · ${clock(seconds)}` : 'Record voice'}
                </button>
                <button className="btn btn-outline" disabled={busy || active !== 'device' || !devices?.camera || full} onClick={() => setCamera(true)}>
                  <Camera className="size-4" aria-hidden /> Take photo
                </button>
              </div>
            </div>

            <div className={`rounded-xl border p-4 ${active === 'upload' ? 'border-[#0068b5] bg-sky-50/60' : 'border-slate-200'}`}>
              <label className="flex cursor-pointer items-start gap-2">
                <input
                  type="radio"
                  name="capture-with"
                  className="mt-1"
                  checked={active === 'upload'}
                  // A running recording is stopped from the other group first.
                  disabled={busy || !!recording || !mode}
                  onChange={() => setMode('upload')}
                />
                <span>
                  <span className="block text-sm font-medium">File upload</span>
                  <span className="block text-xs text-slate-500">Photos, scans or recordings that are already saved as files.</span>
                </span>
              </label>
              <div className="mt-3 flex flex-wrap gap-2">
                <input
                  ref={fileInput}
                  type="file"
                  multiple
                  className="hidden"
                  accept={config?.upload.accept.join(',')}
                  onChange={(e) => {
                    const files = Array.from(e.target.files ?? [])
                    e.target.value = ''
                    if (files.length) add(files)
                  }}
                />
                <button className="btn btn-outline" disabled={busy || active !== 'upload' || full} onClick={() => fileInput.current?.click()}>
                  <Upload className="size-4" aria-hidden /> Choose files
                </button>
              </div>
            </div>
          </div>
        </fieldset>

        <div className="mt-5 rounded-xl border border-slate-200 p-4" aria-labelledby="pending-title">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h3 id="pending-title" className="text-sm font-semibold">
              In this observation{items.length ? ` (${items.length})` : ''}
            </h3>
            <button className="btn btn-primary" disabled={busy || !!recording || items.length === 0 || tooLarge} onClick={send}>
              {busy ? <LoaderCircle className="size-4 animate-spin" aria-hidden /> : <ScanText className="size-4" aria-hidden />}
              {busy ? 'Sending…' : items.length > 1 ? 'Read as one observation' : 'Read observation'}
            </button>
          </div>
          {items.length === 0 ? (
            <p className="mt-2 text-sm text-slate-500">
              Nothing captured yet. Everything you add here, photos and a voice note together if you like, is read as one
              observation, reviewed once and signed as one record.
            </p>
          ) : (
            <ul className="mt-3 divide-y divide-slate-100">
              {items.map((item) => (
                <li key={item.id} className="flex items-center gap-3 py-2">
                  {item.file.type.startsWith('image/') ? (
                    <img src={item.url} alt="" className="size-14 shrink-0 rounded-lg border border-slate-200 object-cover" />
                  ) : item.file.type.startsWith('audio/') ? (
                    <span className="flex size-14 shrink-0 items-center justify-center rounded-lg bg-sky-50 text-[#0068b5]">
                      <Mic className="size-5" aria-hidden />
                    </span>
                  ) : (
                    <span className="flex size-14 shrink-0 items-center justify-center rounded-lg bg-sky-50 text-[#0068b5]">
                      <FileText className="size-5" aria-hidden />
                    </span>
                  )}
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{item.file.name}</span>
                    <span className="block text-xs text-slate-500">{formatSize(item.file.size)}</span>
                    {item.file.type.startsWith('audio/') && <audio controls src={item.url} className="mt-1 h-8 w-full max-w-xs" />}
                  </span>
                  <button className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 disabled:opacity-50" disabled={busy} onClick={() => remove(item)} aria-label={`Remove ${item.file.name}`}>
                    <X className="size-4" />
                  </button>
                </li>
              ))}
            </ul>
          )}
          {recording && <p className="mt-2 text-xs text-slate-500">Recording… Stop it to add the voice note. You can take photos meanwhile.</p>}
          {tooLarge && config && (
            <p className="mt-2 text-xs text-red-700">
              These files are {formatSize(totalBytes)} together; one observation holds up to {config.upload.max_mb} MB. Remove some.
            </p>
          )}
        </div>

        <p className="mt-3 text-xs text-slate-500">
          Photos and scans: JPEG, PNG, WebP, BMP, TIFF or PDF. Voice notes: WAV, MP3, M4A, WebM, Ogg or FLAC.
          {config ? ` One observation holds up to ${config.upload.max_files} files, ${config.upload.max_pages} pages and ${config.upload.max_mb} MB.` : ''}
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
          {open.map((o: Observation) => (
            <li key={o.id}>
              <Link href={`/observations/${o.id}`} className="flex items-center gap-3 rounded-xl px-2 py-2 hover:bg-slate-50">
                <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-sky-50 text-[#0068b5]">
                  <SourceIcon sources={o.sources} className="size-4" />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{o.text.split('\n')[0] || o.sources[0]?.name}</span>
                  <span className="block truncate text-xs text-slate-500">
                    {[sourceSummary(o.sources), formatTime(o.created_at), o.sample_id ? `Sample ${o.sample_id}` : 'No sample yet'].join(' · ')}
                  </span>
                </span>
                <span className={`rounded-full border px-2 py-0.5 text-xs font-medium ${TONE_PILL[STATUS[o.status].tone]}`}>{STATUS[o.status].label}</span>
                <ArrowRight className="size-4 text-slate-400" aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
      </section>

      {camera && (
        <CameraDialog
          title="Take a photo of the bench note"
          action="Use this photo"
          onClose={() => setCamera(false)}
          onPhoto={(file) => {
            setCamera(false)
            add([file])
          }}
        />
      )}
    </div>
  )
}
