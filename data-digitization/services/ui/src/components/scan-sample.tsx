// SPDX-FileCopyrightText: (C) 2026 Intel Corporation
// SPDX-License-Identifier: Apache-2.0
'use client'

import { ScanText, Upload } from 'lucide-react'
import { useRef, useState } from 'react'
import { CameraDialog } from '@/components/camera-dialog'
import { api, type ScanResult } from '@/lib/api'

/** Reads the sample ID from the tube label (barcode or printed text), with the camera or from a
 * photo. Only an ID that is in the sample registry is handed on; otherwise the dialog says what
 * the label reads. */
export function ScanSampleButton({ disabled, onResult }: { disabled?: boolean; onResult: (result: ScanResult) => void }) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)

  const read = async (photo: File) => {
    setBusy(true)
    setMessage(null)
    try {
      const result = await api.scanSample(photo)
      if (result.valid) {
        onResult(result)
        setOpen(false)
      } else if (result.sample_id) {
        const nearest = result.suggestions.length ? ` Did you mean ${result.suggestions.join(' or ')}?` : ''
        setMessage(`The label reads “${result.sample_id}”, which is not in the sample registry.${nearest} Scan again, or close this and type the ID.`)
      } else if (result.read.trim()) {
        const seen = result.read.replace(/\s+/g, ' ').trim().slice(0, 60)
        setMessage(`The label reads “${seen}”, and no sample ID from the registry is in it. Scan again, or close this and type the ID.`)
      } else {
        setMessage('No sample ID could be read from the label. Hold it closer and flat, or type the ID.')
      }
    } catch (e) {
      setMessage(e instanceof Error ? e.message : 'The label could not be read')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <button
        type="button"
        className="btn btn-outline shrink-0"
        disabled={disabled}
        onClick={() => {
          setMessage(null)
          setOpen(true)
        }}
      >
        <ScanText className="size-4" aria-hidden /> Scan label
      </button>
      {open && (
        <CameraDialog
          title="Scan the sample label"
          action="Read label"
          busy={busy}
          message={message}
          onPhoto={read}
          onClose={() => setOpen(false)}
          extra={
            <>
              <input
                ref={fileInput}
                type="file"
                className="hidden"
                accept="image/*"
                onChange={(e) => {
                  const photo = e.target.files?.[0]
                  e.target.value = ''
                  if (photo) read(photo)
                }}
              />
              <button type="button" className="btn btn-outline" disabled={busy} onClick={() => fileInput.current?.click()}>
                <Upload className="size-4" aria-hidden /> Upload a photo of the label
              </button>
            </>
          }
        />
      )}
    </>
  )
}
