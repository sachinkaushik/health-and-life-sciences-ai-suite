// SPDX-FileCopyrightText: (C) 2026 Intel Corporation
// SPDX-License-Identifier: Apache-2.0
import { FileText, Image as ImageIcon, Mic } from 'lucide-react'
import type { Source } from '@/lib/api'

const ICON = { image: ImageIcon, pdf: FileText, audio: Mic }

/** The icon of an observation's first file. */
export function SourceIcon({ sources, className }: { sources: Source[]; className?: string }) {
  const Icon = ICON[sources[0]?.kind ?? 'image']
  return <Icon className={className} aria-hidden />
}
