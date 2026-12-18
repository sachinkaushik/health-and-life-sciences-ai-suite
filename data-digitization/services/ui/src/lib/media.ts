// SPDX-FileCopyrightText: (C) 2026 Intel Corporation
// SPDX-License-Identifier: Apache-2.0

/** Voice notes from the microphone and photos from the camera. Browsers allow them only on https
 * or localhost. */

export const mediaAvailable = () => typeof navigator !== 'undefined' && !!navigator.mediaDevices?.getUserMedia

export interface CaptureDevices {
  camera: boolean
  microphone: boolean
}

/** Whether this computer has a camera and a microphone the page could use. Asks for no permission. */
export async function captureDevices(): Promise<CaptureDevices> {
  if (!mediaAvailable()) return { camera: false, microphone: false }
  try {
    const devices = await navigator.mediaDevices.enumerateDevices()
    return {
      camera: devices.some((d) => d.kind === 'videoinput'),
      microphone: devices.some((d) => d.kind === 'audioinput'),
    }
  } catch {
    return { camera: false, microphone: false }
  }
}

const stamp = () => new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)

export interface Recording {
  /** Stops and returns the voice note as a file named for its container. */
  stop: () => Promise<File>
  cancel: () => void
}

export async function recordVoice(): Promise<Recording> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
  const recorder = new MediaRecorder(stream)
  const chunks: Blob[] = []
  recorder.ondataavailable = (event) => {
    if (event.data.size > 0) chunks.push(event.data)
  }
  recorder.start()
  const release = () => stream.getTracks().forEach((track) => track.stop())
  return {
    stop: () =>
      new Promise<File>((resolve) => {
        recorder.onstop = () => {
          release()
          const type = recorder.mimeType
          const extension = type.includes('ogg') ? 'ogg' : type.includes('mp4') ? 'm4a' : 'webm'
          resolve(new File(chunks, `voice-note-${stamp()}.${extension}`, { type }))
        }
        recorder.stop()
      }),
    cancel: () => {
      recorder.onstop = null
      if (recorder.state !== 'inactive') recorder.stop()
      release()
    },
  }
}

/** The current frame of a camera preview as a JPEG file. */
export function photoFrom(video: HTMLVideoElement): Promise<File> {
  const canvas = document.createElement('canvas')
  canvas.width = video.videoWidth
  canvas.height = video.videoHeight
  canvas.getContext('2d')?.drawImage(video, 0, 0)
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (blob) => (blob ? resolve(new File([blob], `bench-note-${stamp()}.jpg`, { type: 'image/jpeg' })) : reject(new Error('No picture'))),
      'image/jpeg',
      0.92,
    ),
  )
}
