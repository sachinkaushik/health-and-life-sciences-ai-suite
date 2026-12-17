// SPDX-FileCopyrightText: (C) 2026 Intel Corporation
// SPDX-License-Identifier: Apache-2.0
'use client'

import { Camera, LoaderCircle, X } from 'lucide-react'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { photoFrom } from '@/lib/media'

/** A camera preview with one button that hands the current frame to `onPhoto`. */
export function CameraDialog({ title, action, busy = false, message, extra, onPhoto, onClose }: {
  title: string
  action: string
  busy?: boolean
  message?: string | null
  /** Shown left of the buttons, also when the camera cannot be opened. */
  extra?: ReactNode
  onPhoto: (file: File) => void
  onClose: () => void
}) {
  const video = useRef<HTMLVideoElement>(null)
  const [error, setError] = useState<string | null>(null)
  const [live, setLive] = useState(false)

  useEffect(() => {
    const unavailable = () => setError('The camera could not be opened. Allow camera access for this page, or upload a photo instead.')
    if (!navigator.mediaDevices?.getUserMedia) return unavailable()
    let stream: MediaStream | undefined
    let closed = false
    navigator.mediaDevices
      // The rear camera on a tablet or phone; any camera on a PC.
      .getUserMedia({ video: { facingMode: 'environment', width: { ideal: 1920 }, height: { ideal: 1080 } } })
      .then((s) => {
        if (closed) return s.getTracks().forEach((t) => t.stop())
        stream = s
        if (video.current) video.current.srcObject = s
      })
      .catch(unavailable)
    return () => {
      closed = true
      stream?.getTracks().forEach((t) => t.stop())
    }
  }, [])

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4" role="dialog" aria-modal="true" aria-label={title}>
      <div className="card w-full max-w-3xl p-4">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold">{title}</h2>
          <button className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100" onClick={onClose} aria-label="Close">
            <X className="size-4" />
          </button>
        </div>
        {error ? (
          <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">{error}</p>
        ) : (
          <video ref={video} autoPlay playsInline muted onPlaying={() => setLive(true)} className="mt-3 aspect-video w-full rounded-lg bg-slate-900 object-contain" />
        )}
        {message && (
          <p role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
            {message}
          </p>
        )}
        <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
          {extra && <div className="mr-auto">{extra}</div>}
          <button className="btn btn-outline" onClick={onClose}>
            Cancel
          </button>
          <button className="btn btn-primary" disabled={!live || busy} onClick={() => video.current && photoFrom(video.current).then(onPhoto)}>
            {busy ? <LoaderCircle className="size-4 animate-spin" aria-hidden /> : <Camera className="size-4" aria-hidden />} {action}
          </button>
        </div>
      </div>
    </div>
  )
}
