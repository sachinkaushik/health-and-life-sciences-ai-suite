// SPDX-FileCopyrightText: (C) 2026 Intel Corporation
// SPDX-License-Identifier: Apache-2.0
'use client'

import { ClipboardCheck, FlaskConical, Gauge, ShieldCheck } from 'lucide-react'
import Image from 'next/image'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { api } from '@/lib/api'
import { usePerson } from '@/lib/person'
import { usePolling } from '@/lib/use-polling'

const PAGES = [
  { href: '/', label: 'Capture', icon: FlaskConical },
  { href: '/history', label: 'Observations', icon: ClipboardCheck },
  { href: '/system', label: 'System', icon: Gauge },
]

export function TopBar() {
  const pathname = usePathname()
  const status = usePolling(api.status, 5000)
  const [person, setPerson] = usePerson()
  const notReady = status.data?.services.filter((s) => !s.ready) ?? []

  return (
    <header className="sticky top-0 z-40 flex h-14 shrink-0 items-center gap-3 bg-gradient-to-r from-[#00285a] to-[#0068b5] px-3 text-white shadow-sm sm:gap-6 sm:px-5">
      <Link href="/" className="flex shrink-0 items-center gap-3">
        <Image src="/logo-classicblue-white.svg" alt="Intel" width={56} height={23} priority />
        <span className="hidden border-l border-white/30 pl-3 text-sm font-semibold whitespace-nowrap sm:inline">Data Digitization</span>
      </Link>

      <nav className="flex h-full items-stretch gap-1" aria-label="Main">
        {PAGES.map(({ href, label, icon: Icon }) => {
          const active = href === '/' ? pathname === '/' : pathname.startsWith(href)
          return (
            <Link
              key={href}
              href={href}
              aria-current={active ? 'page' : undefined}
              aria-label={label}
              className={`flex items-center gap-2 border-b-2 px-3 text-sm font-medium ${
                active ? 'border-white text-white' : 'border-transparent text-white/70 hover:text-white'
              }`}
            >
              <Icon className="size-4" aria-hidden />
              <span className="hidden lg:inline">{label}</span>
            </Link>
          )
        })}
      </nav>

      <div className="ml-auto flex items-center gap-2 text-xs">
        <label className="hidden items-center gap-2 md:flex">
          <span className="text-white/70">Your name</span>
          <input
            className="w-40 rounded-md border border-white/25 bg-white/10 px-2 py-1 text-white placeholder:text-white/50 focus:outline-2 focus:outline-white/60"
            value={person}
            onChange={(e) => setPerson(e.target.value)}
            placeholder="Required to review"
            maxLength={100}
          />
        </label>
        <span className="hidden items-center gap-1.5 rounded-full border border-white/25 bg-white/10 px-3 py-1 xl:inline-flex">
          <ShieldCheck className="size-3.5" aria-hidden /> On-device AI
        </span>
        <span
          role="status"
          title={notReady.length ? `Waiting for: ${notReady.map((s) => s.label).join(', ')}` : undefined}
          className="inline-flex items-center gap-1.5 rounded-full border border-white/25 bg-white/10 px-3 py-1 whitespace-nowrap"
        >
          <span
            className={`size-2 rounded-full ${!status.data ? 'bg-white/50' : status.data.ready ? 'bg-emerald-300' : 'bg-amber-300'}`}
            aria-hidden
          />
          {!status.data ? 'Checking…' : status.data.ready ? 'AI ready' : `${notReady.length} service${notReady.length > 1 ? 's' : ''} not ready`}
        </span>
      </div>
    </header>
  )
}
