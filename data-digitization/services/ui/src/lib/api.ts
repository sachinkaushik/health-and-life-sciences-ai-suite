// SPDX-FileCopyrightText: (C) 2026 Intel Corporation
// SPDX-License-Identifier: Apache-2.0

/** The Data Digitization API (digitization-service), reached through the gateway at /api. */

export type ObservationStatus = 'processing' | 'review' | 'approved' | 'rejected' | 'error'

/** A run of words both readings agree on, or what each read instead. */
export interface Segment {
  same: boolean
  ocr: string
  vision: string
}

export interface HistoryEvent {
  at: string
  actor: string
  action: string
  details: Record<string, unknown>
}

export type SourceKind = 'image' | 'pdf' | 'audio'

/** One original file of an observation: a photo, a scan or a voice note. */
export interface Source {
  kind: SourceKind
  name: string
  media_type: string
  sha256: string
  size: number
  /** Pages of a photo or scan; 0 for a voice note. */
  pages: number
}

export interface Observation {
  id: string
  status: ObservationStatus
  error: string | null
  warnings: string[]
  /** The files captured together for this observation, in the order captured. */
  sources: Source[]
  language: string
  pages: number
  readings: {
    ocr?: { text: string; confidence: number | null }
    vision_language?: { text: string }
    speech_to_text?: { text: string; language: string }
  }
  comparison: { agreement: number; segments: Segment[] } | null
  text: string
  tags: Record<string, string>
  sample_id: string | null
  /** How the sample ID was entered: from the tube label, by hand, or found in the note. */
  sample_source: 'scanned' | 'typed' | 'note' | null
  sample_valid: boolean
  sample_suggestions: string[]
  batch_id: string | null
  timings: Record<string, number>
  created_at: string
  updated_at: string
  reviewed_by: string | null
  approved_at: string | null
  signature: string | null
  signature_algorithm: string | null
  signature_provider: 'tpm' | 'software' | null
  public_key: string | null
  /** In lists, for confirmed observations: the record still matches what was signed. */
  verified?: boolean
  history?: HistoryEvent[]
}

export interface Sample {
  sample_id: string
  batch_id: string
  description: string
}

/** What a tube label says. `sample_id` is set whenever the label carries an ID; `valid` says
 * whether it is in the sample registry. */
export interface ScanResult {
  sample_id: string | null
  valid: boolean
  batch_id: string | null
  method: 'barcode' | 'text' | null
  read: string
  suggestions: string[]
}

export type SampleEntry = 'scanned' | 'typed'

export interface ServiceState {
  id: string
  label: string
  ready: boolean
  error?: string | null
}

export interface AppStatus {
  ready: boolean
  services: ServiceState[]
}

export interface Signing {
  configured: string
  algorithm: string
  provider: 'tpm' | 'software' | null
  ready: boolean
  fingerprint?: string
  error?: string
}

export interface AppConfig {
  speech_to_text: { model: string; device: string }
  ocr: { model: string; device: string }
  vision_language: { model: string; device: string }
  signing: Signing
  tags: Record<string, { description: string; values: string[] }>
  upload: { max_mb: number; max_files: number; max_pages: number; accept: string[] }
}

export interface Verification {
  ok: boolean
  checks: { name: string; ok: boolean; detail: string }[]
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message)
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`/api${path}`, init)
  if (!resp.ok) {
    let detail = resp.statusText
    try {
      const body = await resp.json()
      detail = typeof body.detail === 'string' ? body.detail : detail
    } catch {
      // not JSON
    }
    throw new ApiError(detail || `Request failed (${resp.status})`, resp.status)
  }
  return resp.status === 204 ? (undefined as T) : resp.json()
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export const api = {
  status: () => request<AppStatus>('/status'),
  config: () => request<AppConfig>('/config'),
  metrics: () => request<{ available: boolean; metrics?: unknown; platform?: unknown }>('/metrics'),
  samples: () => request<Sample[]>('/samples'),
  scanSample: (photo: File) => {
    const form = new FormData()
    form.append('file', photo, photo.name)
    return request<ScanResult>('/samples/scan', { method: 'POST', body: form })
  },
  observations: (filter: { status?: string; sample_id?: string } = {}) => {
    const query = new URLSearchParams(Object.entries(filter).filter(([, v]) => v) as [string, string][])
    return request<Observation[]>(`/observations${query.size ? `?${query}` : ''}`)
  },
  observation: (id: string) => request<Observation>(`/observations/${id}`),
  /** The files become one observation: read together, reviewed and signed as one record. */
  capture: (files: File[], options: { language: string; sampleId: string; sampleSource: SampleEntry; capturedBy: string }) => {
    const form = new FormData()
    for (const file of files) form.append('file', file, file.name)
    form.append('language', options.language)
    if (options.sampleId) {
      form.append('sample_id', options.sampleId)
      form.append('sample_source', options.sampleSource)
    }
    if (options.capturedBy) form.append('captured_by', options.capturedBy)
    return request<Observation>('/observations', { method: 'POST', body: form })
  },
  edit: (
    id: string,
    body: { reviewer: string; text?: string; tags?: Record<string, string>; sample_id?: string; sample_source?: SampleEntry },
  ) => request<Observation>(`/observations/${id}`, json('PATCH', body)),
  suggestTags: (id: string, reviewer: string) => request<Observation>(`/observations/${id}/tags`, json('POST', { reviewer })),
  approve: (id: string, reviewer: string) => request<Observation>(`/observations/${id}/approve`, json('POST', { reviewer })),
  reject: (id: string, reviewer: string, reason: string) =>
    request<Observation>(`/observations/${id}/reject`, json('POST', { reviewer, reason })),
  processAgain: (id: string) => request<Observation>(`/observations/${id}/process`, { method: 'POST' }),
  remove: (id: string) => request<void>(`/observations/${id}`, { method: 'DELETE' }),
  verification: (id: string) => request<Verification>(`/observations/${id}/verification`),
}

export const LANGUAGES: { value: string; label: string }[] = [
  { value: 'auto', label: 'Auto-detect' },
  { value: 'en', label: 'English' },
  { value: 'zh', label: 'Chinese' },
  { value: 'de', label: 'German' },
  { value: 'fr', label: 'French' },
  { value: 'es', label: 'Spanish' },
  { value: 'hi', label: 'Hindi' },
  { value: 'ja', label: 'Japanese' },
  { value: 'ko', label: 'Korean' },
]

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function formatSize(bytes: number): string {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

/** As the service compares sample IDs: S-12, s12 and "S 12" are the same. */
export const sampleKey = (value: string) => value.toUpperCase().replace(/[^A-Z0-9]/g, '')

export const SAMPLE_SOURCE_LABEL: Record<NonNullable<Observation['sample_source']>, string> = {
  scanned: 'Scanned from the tube label',
  typed: 'Typed by hand',
  note: 'Found in the note',
}

export type Tone = 'success' | 'warning' | 'info' | 'danger' | 'muted'

export const TONE_PILL: Record<Tone, string> = {
  success: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  warning: 'border-amber-200 bg-amber-50 text-amber-700',
  info: 'border-sky-200 bg-sky-50 text-sky-700',
  danger: 'border-red-200 bg-red-50 text-red-700',
  muted: 'border-slate-200 bg-slate-50 text-slate-500',
}

export const STATUS: Record<ObservationStatus, { label: string; tone: Tone }> = {
  processing: { label: 'Reading', tone: 'info' },
  review: { label: 'Needs review', tone: 'warning' },
  approved: { label: 'Confirmed', tone: 'success' },
  rejected: { label: 'Rejected', tone: 'muted' },
  error: { label: 'Failed', tone: 'danger' },
}

export const SOURCE_LABEL: Record<SourceKind, string> = {
  image: 'Photo',
  pdf: 'Scanned PDF',
  audio: 'Voice note',
}

const SOURCE_PLURAL: Record<SourceKind, string> = { image: 'photos', pdf: 'scanned PDFs', audio: 'voice notes' }

/** What an observation was captured from: "Photo", or "2 photos + voice note". */
export function sourceSummary(sources: Source[]): string {
  if (sources.length === 1) return SOURCE_LABEL[sources[0].kind]
  const parts = (['image', 'pdf', 'audio'] as const).flatMap((kind) => {
    const count = sources.filter((s) => s.kind === kind).length
    return count === 0 ? [] : [count === 1 ? SOURCE_LABEL[kind].toLowerCase() : `${count} ${SOURCE_PLURAL[kind]}`]
  })
  const summary = parts.join(' + ')
  return summary.charAt(0).toUpperCase() + summary.slice(1)
}
