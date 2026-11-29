/**
 * Emergency hardware & Capacitor bridge for SHE-Route PWA.
 *
 * Implements genuine browser-supported siren (Web Audio API) and torch strobe
 * (MediaDevices ImageCapture torch constraint), and exposes clean capability flags
 * for future Capacitor Android native plugins (ForegroundService siren, CameraManager
 * torch, background GPS, lock-screen triggers, and closed-app push).
 */

let audioCtx = null
let primedCtx = null
let sirenOsc = null
let sirenGain = null
let sirenInterval = null

let torchStream = null
let torchTrack = null
let torchInterval = null
let torchStateOn = false

export function isCapacitorNative() {
  return Boolean(typeof window !== 'undefined' && window.Capacitor?.isNativePlatform?.())
}

export function prepareEmergencyAudio() {
  const AudioCtor = typeof window !== 'undefined' && (window.AudioContext || window.webkitAudioContext)
  if (!AudioCtor) return
  try {
    if (!primedCtx || primedCtx.state === 'closed') {
      primedCtx = new AudioCtor()
    }
    if (primedCtx.state === 'suspended') {
      primedCtx.resume().catch(() => {})
    }
  } catch { /* ignore */ }
}

export function getPlatformCapabilities() {
  const native = isCapacitorNative()
  const hasAudio = Boolean(typeof window !== 'undefined' && (window.AudioContext || window.webkitAudioContext))
  const hasMedia = Boolean(typeof navigator !== 'undefined' && navigator.mediaDevices?.getUserMedia)
  const hasGeo   = Boolean(typeof navigator !== 'undefined' && navigator.geolocation)

  return {
    runtime: native ? 'capacitor_android' : 'browser_pwa',
    supportedNow: {
      foregroundSiren: hasAudio,
      cameraTorchProbe: hasMedia,
      foregroundGps: hasGeo,
    },
    requiresNativeAndroid: {
      backgroundSiren: !native,
      backgroundFlashlight: !native,
      backgroundLocationTracking: !native,
      lockScreenAndHardwareButtonTriggers: !native,
      closedAppPushAndCarrierSms: !native,
    },
  }
}

export function startEmergencySiren() {
  stopEmergencySiren()
  const AudioCtor = typeof window !== 'undefined' && (window.AudioContext || window.webkitAudioContext)
  if (!AudioCtor) {
    return { active: false, reason: 'Web Audio API is not supported in this browser.' }
  }
  try {
    audioCtx = primedCtx && primedCtx.state !== 'closed' ? primedCtx : new AudioCtor()
    primedCtx = null
    if (audioCtx.state === 'suspended') {
      audioCtx.resume().catch(() => {})
    }
    sirenOsc = audioCtx.createOscillator()
    sirenGain = audioCtx.createGain()
    sirenOsc.type = 'sawtooth'
    sirenOsc.frequency.setValueAtTime(720, audioCtx.currentTime)
    sirenGain.gain.setValueAtTime(0.35, audioCtx.currentTime)

    sirenOsc.connect(sirenGain)
    sirenGain.connect(audioCtx.destination)
    sirenOsc.start()

    let high = false
    sirenInterval = setInterval(() => {
      if (!audioCtx || !sirenOsc) return
      high = !high
      sirenOsc.frequency.setTargetAtTime(high ? 1180 : 660, audioCtx.currentTime, 0.04)
    }, 320)

    return { active: true, mode: isCapacitorNative() ? 'capacitor_audio' : 'browser_web_audio', reason: '' }
  } catch (err) {
    stopEmergencySiren()
    return { active: false, reason: err?.message || 'Could not start device audio siren.' }
  }
}

export function stopEmergencySiren() {
  if (sirenInterval) {
    clearInterval(sirenInterval)
    sirenInterval = null
  }
  try { sirenOsc?.stop() } catch { /* ignore */ }
  try { sirenOsc?.disconnect() } catch { /* ignore */ }
  try { sirenGain?.disconnect() } catch { /* ignore */ }
  try { audioCtx?.close() } catch { /* ignore */ }
  sirenOsc = null
  sirenGain = null
  audioCtx = null
}

export async function startTorchStrobe() {
  stopTorchStrobe()
  if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
    return {
      active: false,
      supported: false,
      reason: 'Camera torch API requires HTTPS / localhost and MediaDevices support.',
    }
  }

  try {
    torchStream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: 'environment' } },
      audio: false,
    })
    torchTrack = torchStream.getVideoTracks?.()[0] || null
    const caps = torchTrack?.getCapabilities?.() || {}
    if (!torchTrack || !caps.torch) {
      stopTorchStrobe()
      return {
        active: false,
        supported: false,
        reason: 'Hardware flashlight torch constraint is not supported by this browser/camera.',
      }
    }

    torchStateOn = true
    await torchTrack.applyConstraints({ advanced: [{ torch: true }] })
    torchInterval = setInterval(() => {
      if (!torchTrack) return
      torchStateOn = !torchStateOn
      torchTrack.applyConstraints({ advanced: [{ torch: torchStateOn }] }).catch(() => {})
    }, 380)

    return { active: true, supported: true, reason: '' }
  } catch (err) {
    stopTorchStrobe()
    return {
      active: false,
      supported: false,
      reason: err?.name === 'NotAllowedError'
        ? 'Camera permission denied — hardware flashlight strobe unavailable.'
        : (err?.message || 'Flashlight unavailable on this device.'),
    }
  }
}

export function stopTorchStrobe() {
  if (torchInterval) {
    clearInterval(torchInterval)
    torchInterval = null
  }
  if (torchTrack) {
    try { torchTrack.applyConstraints({ advanced: [{ torch: false }] }).catch(() => {}) } catch { /* ignore */ }
    try { torchTrack.stop() } catch { /* ignore */ }
  }
  if (torchStream) {
    for (const t of torchStream.getTracks()) {
      try { t.stop() } catch { /* ignore */ }
    }
  }
  torchStateOn = false
  torchTrack = null
  torchStream = null
}
