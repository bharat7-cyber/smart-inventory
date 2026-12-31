/**
 * src/pages/VerificationPage.jsx
 * Verification panel UI displaying real-time stock processing records.
 * Embeds the live MJPEG camera stream directly within the React layout.
 *
 * Camera Sources
 * ──────────────
 * laptop  → MJPEG from backend  /api/detection/video-feed?camera_type=laptop
 *           Backend opens the local webcam via OpenCV.
 *
 * pi      → MJPEG from backend  /api/detection/video-feed?camera_type=pi
 *           Backend reads from the configured Raspberry Pi MJPEG URL.
 *
 * mobile  → MJPEG from backend  /api/detection/video-feed?camera_type=mobile&session_id=X
 *           Flow:
 *             1. Desktop calls POST /api/mobile-camera/session → gets session_id + pairing_url
 *             2. Desktop shows pairing_url as a QR code inside the viewport.
 *             3. Operator scans QR → phone opens /mobile-cam?session=X (backend HTML page).
 *             4. Phone page runs getUserMedia and POSTs JPEG frames to
 *                POST /api/mobile-camera/ingest/{session_id} at ~15 fps.
 *             5. Backend annotates each frame (YOLO / mismatch) and stores it.
 *             6. Desktop <img> polls the backend MJPEG relay exactly like laptop/Pi.
 *
 * All three sources use the same <img src={streamUrl}> viewport element.
 * All existing functionality (polling, activation, overlays, barcode,
 * invoice matching, audit finalization) is 100% unchanged.
 */
import { useState, useEffect, useRef, useCallback } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { invoiceAPI, detectionAPI, mobileCameraAPI } from '../services/api'
import toast from 'react-hot-toast'
import {
  Play, Pause, ArrowLeftRight, CheckCircle,
  AlertCircle, Loader2, RefreshCw, Flag, FileText,
  Camera, Monitor, Cpu, Smartphone, QrCode
} from 'lucide-react'

// ── Camera source constants ───────────────────────────────────
const CAM = { LAPTOP: 'laptop', PI: 'pi', MOBILE: 'mobile' }

// ── QR code renderer (inline — no extra npm package needed) ──
// Uses the free QR Server API to generate a PNG QR code via <img>.
// Works on any network where the desktop browser has internet access.
// If the deployment is fully air-gapped, swap this component for
// `import { QRCodeSVG } from 'qrcode.react'` after `npm i qrcode.react`.
function QRCodeImage({ url, size = 160 }) {
  const encoded = encodeURIComponent(url)
  return (
    <img
      src={`https://api.qrserver.com/v1/create-qr-code/?size=${size}x${size}&data=${encoded}&margin=2`}
      alt="QR code"
      width={size}
      height={size}
      style={{ imageRendering: 'pixelated', borderRadius: 4 }}
    />
  )
}

export default function VerificationPage() {
  const { invoiceId } = useParams()
  const navigate = useNavigate()

  const [invoices, setInvoices]     = useState([])
  const [selectedId, setSelectedId] = useState(invoiceId ? parseInt(invoiceId) : null)
  const [liveStatus, setLiveStatus] = useState(null)
  const [loading, setLoading]       = useState(false)
  const [polling, setPolling]       = useState(false)

  // ── Unified camera state (same shape for all three sources) ──
  const [cameraType, setCameraType]       = useState(CAM.LAPTOP)
  const [isCameraActive, setIsCameraActive] = useState(false)
  const [streamUrl, setStreamUrl]         = useState('')   // MJPEG <img> src for all sources

  // ── Mobile-specific session state ─────────────────────────────
  // No getUserMedia here — the phone does all of that, not the desktop.
  const [mobileSessionId, setMobileSessionId]   = useState(null)
  const [mobilePairingUrl, setMobilePairingUrl] = useState('')
  const [mobilePhoneReady, setMobilePhoneReady] = useState(false)  // true once phone sends 1st frame
  const mobileStatusRef = useRef(null)   // polling interval for phone-connection check

  const pollRef = useRef(null)

  // ── Invoice loading ───────────────────────────────────────────
  useEffect(() => {
    invoiceAPI.list({ status: 'pending' }).then(({ data }) => setInvoices(data))
  }, [])

  useEffect(() => {
    if (selectedId) {
      loadStatus()
    } else {
      stopCameraSystem()
    }
  }, [selectedId])

  const loadStatus = async () => {
    if (!selectedId) return
    try {
      const { data } = await detectionAPI.liveStatus(selectedId)
      setLiveStatus(data)
    } catch {
      toast.error('Failed to look up inventory data records.')
    }
  }

  // ── Live-status polling (all sources) ────────────────────────
  const startPolling = () => {
    if (pollRef.current) return
    setPolling(true)
    pollRef.current = setInterval(loadStatus, 1500)
    toast.success('Inventory telemetry sync active.')
  }

  const stopPolling = () => {
    setPolling(false)
    if (pollRef.current) {
      clearInterval(pollRef.current)
      pollRef.current = null
    }
  }

  useEffect(() => () => stopPolling(), [])

  // ── Mobile session helpers ────────────────────────────────────

  /** Stop the phone-connection poll and clean up session on the backend. */
  const teardownMobileSession = useCallback(async (sessionId) => {
    if (mobileStatusRef.current) {
      clearInterval(mobileStatusRef.current)
      mobileStatusRef.current = null
    }
    setMobilePhoneReady(false)
    setMobilePairingUrl('')
    if (sessionId) {
      try { await mobileCameraAPI.closeSession(sessionId) } catch { /* silent */ }
    }
    setMobileSessionId(null)
  }, [])

  /**
   * Creates a backend session, shows the QR code, and starts polling
   * /session/{id}/status until the phone sends its first frame.
   * Once phone_connected is true, replaces the QR overlay with the MJPEG relay.
   */
  const setupMobileSession = useCallback(async () => {
    setMobilePhoneReady(false)

    let sessionId, pairingUrl
    try {
      const { data } = await mobileCameraAPI.createSession()
      sessionId  = data.session_id
      pairingUrl = data.pairing_url
    } catch (err) {
      toast.error('Failed to create mobile camera session.')
      return
    }

    setMobileSessionId(sessionId)
    setMobilePairingUrl(pairingUrl)

    // Poll backend until phone connects (sends first frame)
    mobileStatusRef.current = setInterval(async () => {
      try {
        const { data: st } = await mobileCameraAPI.sessionStatus(sessionId)
        if (st.phone_connected) {
          clearInterval(mobileStatusRef.current)
          mobileStatusRef.current = null
          setMobilePhoneReady(true)
          // Now point the MJPEG <img> at the relay — same as laptop/Pi
          const relayUrl = detectionAPI.getVideoFeedUrl(CAM.MOBILE, sessionId)
          setStreamUrl(`${relayUrl}&ts=${Date.now()}`)
          toast.success('Mobile camera stream connected.')
        }
      } catch {
        // Session may have expired — stop polling silently
        clearInterval(mobileStatusRef.current)
        mobileStatusRef.current = null
      }
    }, 1500)
  }, [])

  // Clean up mobile session on unmount
  useEffect(() => {
    return () => {
      if (mobileStatusRef.current) clearInterval(mobileStatusRef.current)
      if (mobileSessionId) mobileCameraAPI.closeSession(mobileSessionId).catch(() => {})
    }
  }, [mobileSessionId])

  // ── Main camera start / stop ──────────────────────────────────

  const startCameraSystem = async () => {
    if (!selectedId) {
      toast.error('Please assign an invoice configuration first.')
      return
    }

    if (cameraType === CAM.MOBILE) {
      setIsCameraActive(true)
      startPolling()
      await setupMobileSession()
      // streamUrl is set later once the phone connects (inside setupMobileSession)
    } else {
      const targetUrl = detectionAPI.getVideoFeedUrl(cameraType)
      setStreamUrl(`${targetUrl}&ts=${Date.now()}`)
      setIsCameraActive(true)
      startPolling()
      toast.success(`Video feed active via [${cameraType.toUpperCase()}] stream source.`)
    }
  }

  const stopCameraSystem = async () => {
    stopPolling()
    setIsCameraActive(false)
    setStreamUrl('')

    // Tear down mobile session if one is open
    if (mobileSessionId) {
      await teardownMobileSession(mobileSessionId)
    }

    try { await detectionAPI.stopFeed() } catch { /* silent */ }
  }

  const toggleCameraState = () => {
    if (isCameraActive) {
      stopCameraSystem()
    } else {
      startCameraSystem()
    }
  }

  // ── Camera source switching ───────────────────────────────────

  const handleCameraHardwareSwitch = async (type) => {
    if (type === cameraType) return

    // Tear down the currently running source
    if (isCameraActive) {
      if (cameraType === CAM.MOBILE && mobileSessionId) {
        await teardownMobileSession(mobileSessionId)
      }
      setStreamUrl('')
      try { await detectionAPI.stopFeed() } catch { /* silent */ }
    }

    setCameraType(type)

    if (isCameraActive) {
      if (type === CAM.MOBILE) {
        await setupMobileSession()
        toast.success('Switched to Mobile Camera — scan QR on your phone.')
      } else {
        const targetUrl = detectionAPI.getVideoFeedUrl(type)
        setStreamUrl(`${targetUrl}&ts=${Date.now()}`)
        toast.success(`Streaming infrastructure reassigned to: ${type.toUpperCase()}`)
      }
    }
  }

  // ── Product pipeline actions (100% unchanged) ─────────────────

  const activateItem = async (itemId) => {
    setLoading(true)
    try {
      await detectionAPI.activate(itemId)
      toast.success('Target product initialized across system context layer.')
      await loadStatus()
      if (!isCameraActive) startCameraSystem()
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Activation sequence failed.')
    } finally {
      setLoading(false)
    }
  }

  const switchProduct = async (targetItemId) => {
    if (!selectedId) return
    setLoading(true)
    try {
      const { data } = await detectionAPI.switchProduct({ invoice_id: selectedId, target_item_id: targetItemId })
      toast.success(`Pipeline target reassigned to: ${data.active_product}`)
      await loadStatus()
      if (!isCameraActive) startCameraSystem()
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Product switch request rejected.')
    } finally {
      setLoading(false)
    }
  }

  const teachProduct = async () => {
    const active = liveStatus?.items.find((i) => i.is_active)
    if (!active) return toast.error('Activate a product first.')
    try {
      const { data } = await detectionAPI.teach(active.id)
      toast.success(`Saved ${data.product} (${data.photos} photo(s)).`)
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Could not save the product.')
    }
  }

  const finalizeInvoice = async () => {
    if (!selectedId) return
    setLoading(true)
    stopCameraSystem()
    try {
      const { data } = await detectionAPI.finalize(selectedId)
      toast.success(`Invoice audit verified. Status: ${data.status}`)
      navigate('/reports')
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Finalization verification checkout failure.')
    } finally {
      setLoading(false)
    }
  }

  // ── Render helpers ────────────────────────────────────────────

  /**
   * True when the <img> MJPEG src is ready to display.
   * For mobile this is only true after the phone connects (mobilePhoneReady).
   * For laptop/Pi it's true as soon as streamUrl is set.
   */
  const mjpegIsLive = isCameraActive && streamUrl && (
    cameraType !== CAM.MOBILE || mobilePhoneReady
  )

  /**
   * True when the mobile QR pairing overlay should be shown:
   * mobile selected, camera active, session created, but phone not yet streaming.
   */
  const showMobileQR = (
    isCameraActive &&
    cameraType === CAM.MOBILE &&
    mobilePairingUrl &&
    !mobilePhoneReady
  )

  const camBtnClass = (type) =>
    `flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all ${
      cameraType === type
        ? 'bg-brand-600 text-white shadow-sm'
        : 'text-ink-muted hover:text-ink'
    }`

  // ── JSX ───────────────────────────────────────────────────────

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
      {/* ── Page header ── */}
      <div className="mb-6 flex flex-col md:flex-row md:items-center md:justify-between border-b border-surface-4 pb-4">
        <div>
          <h1 className="text-2xl font-bold font-display text-ink tracking-tight">Live Verification Pipeline</h1>
          <p className="text-sm text-ink-muted mt-1">Real-time object tracking and quantity validation interface panel.</p>
        </div>

        {liveStatus && (
          <div className="flex flex-wrap items-center gap-3 mt-4 md:mt-0">
            {/* ── Camera source selector — three buttons, same as before ── */}
            <div className="bg-surface-2 p-1 rounded-xl border border-surface-4 flex gap-1">
              <button onClick={() => handleCameraHardwareSwitch(CAM.LAPTOP)} className={camBtnClass(CAM.LAPTOP)}>
                <Monitor size={13} /> Laptop Cam
              </button>
              <button onClick={() => handleCameraHardwareSwitch(CAM.PI)} className={camBtnClass(CAM.PI)}>
                <Cpu size={13} /> Raspberry Pi
              </button>
              <button onClick={() => handleCameraHardwareSwitch(CAM.MOBILE)} className={camBtnClass(CAM.MOBILE)}>
                <Smartphone size={13} /> Mobile Cam
              </button>
            </div>

            {/* ── Feed toggle ── */}
            <button
              onClick={toggleCameraState}
              className={`flex items-center gap-2 px-4 py-2 rounded-xl font-medium text-xs shadow-sm transition-all ${
                isCameraActive
                  ? 'bg-red-600 hover:bg-red-700 text-white'
                  : 'bg-brand-600 hover:bg-brand-700 text-white'
              }`}
            >
              {isCameraActive ? <><Pause size={14} /> Close Feed</> : <><Play size={14} /> Initialize Feed</>}
            </button>

            <button onClick={loadStatus} className="p-2 bg-surface-3 hover:bg-surface-4 text-ink rounded-xl border border-surface-4 transition-colors">
              <RefreshCw size={15} />
            </button>

            <button onClick={teachProduct} className="px-4 py-2 bg-surface-3 hover:bg-surface-4 text-ink rounded-xl border border-surface-4 font-medium text-xs">
              Teach product
            </button>

            <button
              onClick={finalizeInvoice}
              disabled={loading}
              className="flex items-center gap-2 bg-emerald-600 hover:bg-emerald-700 disabled:bg-emerald-800 text-white px-4 py-2 rounded-xl font-medium text-xs shadow-sm"
            >
              {loading ? <Loader2 size={14} className="animate-spin" /> : <Flag size={14} />}
              Finalize Audit
            </button>
          </div>
        )}
      </div>

      {/* ── Invoice selector ── */}
      {!invoiceId && (
        <div className="bg-surface-2 border border-surface-4 rounded-xl p-4 mb-6 shadow-sm">
          <label className="block text-xs font-semibold uppercase tracking-wider text-ink-muted mb-2">
            Select Active Processing Registry Instance
          </label>
          <select
            className="w-full bg-surface-3 border border-surface-4 text-ink rounded-xl px-3 py-2 text-sm focus:outline-none focus:border-brand-500"
            value={selectedId || ''}
            onChange={(e) => setSelectedId(e.target.value ? parseInt(e.target.value) : null)}
          >
            <option value="">— Select an unverified invoice schema —</option>
            {invoices.map((inv) => (
              <option key={inv.id} value={inv.id}>
                {inv.invoice_number} ({inv.items?.length || 0} items loaded)
              </option>
            ))}
          </select>
        </div>
      )}

      {/* ── Main content ── */}
      {liveStatus ? (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">

          {/* ── CAMERA VIEWPORT ── */}
          <div className="lg:col-span-7 flex flex-col gap-4">
            <div className="bg-zinc-950 rounded-2xl border border-surface-4 overflow-hidden shadow-md flex flex-col relative aspect-video justify-center items-center group">

              {/* ── MJPEG relay img — used by ALL three sources ── */}
              {mjpegIsLive && (
                <img
                  src={streamUrl}
                  alt="YOLOv8 Edge Tracking Video Stream Frame"
                  className="w-full h-full object-contain"
                  onError={() => {
                    toast.error('The system dropped connection to the camera runtime engine stream.')
                    stopCameraSystem()
                  }}
                />
              )}

              {/* ── Mobile QR pairing overlay — shown while waiting for phone ── */}
              {showMobileQR && (
                <div className="absolute inset-0 z-20 bg-zinc-950/97 flex flex-col items-center justify-center gap-4 px-8 text-center">
                  {/* Icon */}
                  <div className="text-4xl">📱</div>

                  {/* Title */}
                  <div className="font-mono text-sm font-bold tracking-widest text-white uppercase">
                    Mobile Camera Pairing
                  </div>

                  {/* QR code */}
                  <div className="p-3 bg-white rounded-xl shadow-[0_0_30px_rgba(0,229,255,0.2)]">
                    <QRCodeImage url={mobilePairingUrl} size={160} />
                  </div>

                  {/* URL */}
                  <div className="text-[10px] text-zinc-500 max-w-[260px] break-all font-mono">
                    {mobilePairingUrl}
                  </div>

                  {/* Session badge */}
                  <div className="font-mono text-[11px] tracking-[2px] text-teal-400">
                    SESSION: {mobileSessionId?.slice(0, 8).toUpperCase()}
                  </div>

                  {/* Waiting indicator */}
                  <div className="flex items-center gap-2 text-[12px] text-zinc-400">
                    <span className="h-2 w-2 rounded-full bg-amber-400 animate-pulse inline-block" />
                    Awaiting mobile connection…
                  </div>

                  {/* Instructions */}
                  <p className="text-[11px] text-zinc-600 max-w-[260px] leading-relaxed">
                    Open your phone camera app, scan the QR code, then tap{' '}
                    <span className="text-zinc-400 font-semibold">Allow</span> when the browser
                    asks for camera access. Keep that tab open.
                  </p>
                </div>
              )}

              {/* ── Offline placeholder ── */}
              {!isCameraActive && (
                <div className="text-center p-8 flex flex-col items-center gap-3">
                  <div className="p-4 bg-zinc-900 rounded-full text-zinc-500 group-hover:text-brand-500 transition-colors">
                    <Camera size={36} />
                  </div>
                  <div className="max-w-xs">
                    <p className="text-sm font-medium text-zinc-400">Hardware Feed Offline</p>
                    <p className="text-xs text-zinc-600 mt-1">
                      {cameraType === CAM.MOBILE
                        ? 'Initialize the mobile feed — a QR code will appear for you to scan with your phone.'
                        : 'Boot up the edge capture feed using the toolbar controls to embed video frames directly inside this viewport block.'}
                    </p>
                  </div>
                  <button
                    onClick={startCameraSystem}
                    className="mt-2 text-xs bg-zinc-800 hover:bg-zinc-700 text-zinc-200 px-4 py-2 rounded-xl transition-colors font-medium border border-zinc-700"
                  >
                    {cameraType === CAM.MOBILE ? 'Show Pairing QR Code' : 'Activate Streaming Engine'}
                  </button>
                </div>
              )}

              {/* ── Live indicator badge ── */}
              {mjpegIsLive && (
                <div className="absolute top-4 left-4 bg-zinc-900/80 backdrop-blur-md px-3 py-1.5 rounded-xl border border-zinc-700/50 flex items-center gap-2 pointer-events-none">
                  <span className="h-2 w-2 rounded-full bg-red-500 animate-pulse" />
                  <span className="font-mono text-[10px] uppercase font-bold tracking-widest text-zinc-300">
                    {cameraType === CAM.MOBILE
                      ? 'MOBILE CAM // LIVE'
                      : `FEED INTERFACE // ${cameraType}`}
                  </span>
                </div>
              )}

              {/* ── Mobile source badge (top-right) ── */}
              {mjpegIsLive && cameraType === CAM.MOBILE && (
                <div className="absolute top-4 right-4 bg-zinc-900/80 backdrop-blur-md px-2.5 py-1.5 rounded-xl border border-zinc-700/50 flex items-center gap-1.5 pointer-events-none">
                  <Smartphone size={11} className="text-brand-400" />
                  <span className="font-mono text-[10px] text-brand-300 tracking-wider">MOBILE</span>
                </div>
              )}
            </div>

            {/* ── Active product tracking banner ── */}
            {liveStatus.active_product ? (
              <div className="bg-brand-500/5 border border-brand-500/20 rounded-2xl p-4 flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="h-2 w-2 rounded-full bg-brand-500 animate-ping" />
                  <p className="text-sm text-ink font-medium">
                    Tracking Filter Class:{' '}
                    <span className="text-brand-400 font-bold uppercase ml-1">{liveStatus.active_product}</span>
                  </p>
                </div>
                <span className="text-[10px] uppercase tracking-wider font-semibold bg-brand-500/10 text-brand-400 px-2.5 py-1 rounded-md border border-brand-500/20">
                  Confidence Threshold &gt;= 85%
                </span>
              </div>
            ) : (
              <div className="bg-amber-500/5 border border-amber-500/20 rounded-2xl p-4 flex items-center gap-3">
                <AlertCircle size={16} className="text-amber-500 flex-shrink-0" />
                <p className="text-sm text-ink-muted">
                  No tracking class targeted. Assign an item line below to begin verification.
                </p>
              </div>
            )}
          </div>

          {/* ── ITEM AUDIT PANEL (100% unchanged) ── */}
          <div className="lg:col-span-5 flex flex-col gap-4">
            <div className="bg-surface-2 border border-surface-4 rounded-2xl p-5 shadow-sm flex-1 flex flex-col">
              <h3 className="font-display font-bold text-sm text-ink mb-4 flex items-center gap-2">
                <FileText size={16} className="text-brand-500" /> Invoice Items Manifest
              </h3>

              <div className="space-y-3 overflow-y-auto pr-1 max-h-[50vh] flex-1">
                {liveStatus.items.map((item) => {
                  const pct =
                    item.expected_qty > 0
                      ? Math.min(100, Math.round((item.detected_qty / item.expected_qty) * 100))
                      : 0
                  const isActive = item.is_active
                  const isPaused = item.is_paused

                  return (
                    <div
                      key={item.id}
                      className={`rounded-xl p-4 border transition-all ${
                        isActive
                          ? 'border-brand-500 bg-brand-500/5 shadow-sm'
                          : isPaused
                          ? 'border-amber-500/40 bg-amber-500/5'
                          : 'border-surface-4 bg-surface-3 hover:border-surface-5'
                      }`}
                    >
                      <div className="flex items-center justify-between mb-2.5">
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="font-semibold text-xs font-mono text-ink-muted bg-surface-4 px-1.5 py-0.5 rounded">
                            QTY {item.expected_qty}
                          </span>
                          <span className="font-medium text-sm text-ink truncate block" title={item.product_name}>
                            {item.product_name}
                          </span>
                        </div>

                        <div className="flex items-center gap-2 flex-shrink-0">
                          <span
                            className={`font-mono text-xs font-bold px-2 py-0.5 rounded-full ${
                              item.detected_qty >= item.expected_qty
                                ? 'bg-emerald-500/10 text-emerald-400'
                                : item.detected_qty > 0
                                ? 'bg-amber-500/10 text-amber-400'
                                : 'bg-surface-4 text-ink-muted'
                            }`}
                          >
                            {item.detected_qty} found
                          </span>

                          {!isActive && (
                            <button
                              onClick={() =>
                                liveStatus.active_product ? switchProduct(item.id) : activateItem(item.id)
                              }
                              disabled={loading}
                              className="bg-surface-4 hover:bg-brand-600 hover:text-white border border-surface-5 text-ink rounded-lg font-medium text-[11px] px-2.5 py-1 flex items-center gap-1 transition-all"
                            >
                              {liveStatus.active_product ? (
                                <><ArrowLeftRight size={12} /> Swap</>
                              ) : (
                                <><Play size={12} /> Run</>
                              )}
                            </button>
                          )}
                        </div>
                      </div>

                      <div className="w-full bg-surface-4 rounded-full h-1.5 overflow-hidden">
                        <div
                          className="h-full rounded-full transition-all duration-500"
                          style={{
                            width: `${pct}%`,
                            backgroundColor: pct >= 100 ? '#10b981' : pct > 0 ? '#f59e0b' : '#6b7280',
                          }}
                        />
                      </div>

                      <div className="flex justify-between items-center mt-1.5">
                        <span className="text-[11px] font-medium text-ink-muted">{pct}% complete</span>
                        <div className="flex gap-2">
                          {item.missing > 0 && (
                            <span className="text-[10px] font-semibold text-red-400 flex items-center gap-0.5">
                              <AlertCircle size={11} /> {item.missing} missing
                            </span>
                          )}
                          {item.detected_qty >= item.expected_qty && (
                            <span className="text-[10px] font-semibold text-emerald-400 flex items-center gap-0.5">
                              <CheckCircle size={11} /> Match Verified
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div className="bg-surface-2 border border-surface-4 rounded-2xl text-center py-16 text-ink-muted shadow-sm">
          {selectedId ? (
            <div className="flex flex-col items-center gap-2">
              <Loader2 size={32} className="animate-spin text-brand-500" />
              <p className="text-sm font-medium mt-2">Spawning live core vision tracking registry matrices...</p>
            </div>
          ) : (
            <div className="max-w-sm mx-auto flex flex-col items-center">
              <div className="h-12 w-12 bg-surface-3 rounded-2xl flex items-center justify-center border border-surface-4 mb-3 text-ink-muted opacity-60">
                <FileText size={22} />
              </div>
              <p className="font-semibold text-sm text-ink">Verification Process Dormant</p>
              <p className="text-xs mt-1">
                Select an active unverified invoice instance configuration registry from the list view to begin
                real-time operations.
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
