// SPDX-FileCopyrightText: (C) 2026 Intel Corporation
// SPDX-License-Identifier: Apache-2.0
'use client'

import { useEffect, useState } from 'react'

const KEY = 'digitization.person'
const CHANGED = 'digitization:person'

/** The name of the person at this browser. The app has no login: the name is what they type, kept
 * in this browser, and written into the review history and the signed record. */
export function usePerson(): [string, (name: string) => void] {
  const [name, setName] = useState('')
  useEffect(() => {
    const read = () => setName(localStorage.getItem(KEY) ?? '')
    read()
    // The top bar and the page each use this hook: keep them, and other tabs, in step.
    window.addEventListener(CHANGED, read)
    window.addEventListener('storage', read)
    return () => {
      window.removeEventListener(CHANGED, read)
      window.removeEventListener('storage', read)
    }
  }, [])
  return [
    name,
    (next: string) => {
      localStorage.setItem(KEY, next)
      window.dispatchEvent(new Event(CHANGED))
    },
  ]
}
