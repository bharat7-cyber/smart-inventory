/**
 * services/api.js
 * Axios instance with JWT interceptor and API endpoint routing.
 *
 * CHANGES vs previous version:
 *  - Removed duplicate request interceptor (was firing auth header twice)
 *  - Added detectionAPI.mobilePush() for direct frame upload calls
 *  - getVideoFeedUrl already handles 'mobile_buffer' — no change needed there
 */
import axios from 'axios'
import toast from 'react-hot-toast'

const API_BASE_URL = import.meta.env?.VITE_API_BASE_URL || ''

const api = axios.create({
  baseURL: `${API_BASE_URL}/api`,
  timeout: 30000,
})

// ── Request interceptor — attach JWT token ────────────────────
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// ── Response interceptor — handle 401 ────────────────────────
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('token')
      window.location.href = '/login'
    }
    return Promise.reject(error)
  }
)

// ─────────────────────────────────────────────────────────────
// AUTHENTICATION
// ─────────────────────────────────────────────────────────────
export const authAPI = {
  login:    (data) => api.post('/auth/login', data),
  register: (data) => api.post('/auth/register', data),
  me:       ()     => api.get('/auth/me'),
}

// ─────────────────────────────────────────────────────────────
// INVOICE MANAGEMENT
// ─────────────────────────────────────────────────────────────
export const invoiceAPI = {
  list:        (params) => api.get('/invoices/', { params }),
  get:         (id)     => api.get(`/invoices/${id}`),
  ocr:         (file)   => {
    const fd = new FormData(); fd.append('file', file)
    return api.post('/invoices/upload-ocr', fd)
  },
  uploadSave:  (file, invoiceNumber, supplierName) => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('invoice_number', invoiceNumber)
    if (supplierName) fd.append('supplier_name', supplierName)
    return api.post('/invoices/upload-save', fd)
  },
  createManual: (data) => api.post('/invoices/manual', data),
}

// ─────────────────────────────────────────────────────────────
// COMPUTER VISION & DETECTION
// ─────────────────────────────────────────────────────────────
export const detectionAPI = {
  liveStatus:     (invoiceId) => api.get(`/detection/live-status/${invoiceId}`),
  activate:       (itemId)    => api.post(`/detection/activate/${itemId}`),
  switchProduct:  (data)      => api.post('/detection/switch-product', data),
  finalize:       (invoiceId) => api.post(`/detection/finalize/${invoiceId}`),
  listReports:    (params)    => api.get('/detection/reports/all', { params }),
  recordDetection: (data)     => api.post('/detection/record', data),

  processFrame: (itemId, file) => {
    const fd = new FormData(); fd.append('file', file)
    return api.post(`/detection/process-frame/${itemId}`, fd)
  },

  teach: (itemId) => api.post(`/detection/teach/${itemId}`),

  stopFeed: () => api.post('/detection/stop-feed'),

  /**
   * Builds the MJPEG stream URL for the given camera type.
   * All three types (laptop / pi / mobile_buffer) go through the same
   * /detection/video-feed endpoint — the backend decides what to stream.
   *
   * @param {'laptop'|'raspberry'|'mobile_buffer'} cameraType
   */
 getVideoFeedUrl: (cameraType = 'laptop', sessionId = '') => {
  const base = API_BASE_URL || window.location.origin

  let url = `${base}/api/detection/video-feed?camera_type=${cameraType}`

  if (sessionId) {
    url += `&session_id=${sessionId}`
  }

  return url
},

  /**
   * mobilePush — sends a single JPEG frame from the phone page to the backend.
   * Used by the mobile capture HTML page served at /mobile-cam; NOT called from
   * the React desktop app.  Kept here for completeness / testing convenience.
   *
   * @param {Blob} blob  JPEG blob from canvas.toBlob()
   * @param {string} sessionId  optional session identifier
   */
  mobilePush: (blob, sessionId = '') => {
    const fd = new FormData()
    fd.append('file', blob, 'mobile-frame.jpg')
    if (sessionId) fd.append('session_id', sessionId)
    // No auth header — this endpoint is intentionally unauthenticated
    return axios.post(`${API_BASE_URL}/api/detection/mobile-push`, fd)
  },
}

// ─────────────────────────────────────────────────────────────
// BARCODE
// ─────────────────────────────────────────────────────────────
export const barcodeAPI = {
  scan: (file) => {
    const fd = new FormData(); fd.append('file', file)
    return api.post('/barcode/scan', fd)
  },
  manual:        (data)   => api.post('/barcode/manual', data),
  list:          (params) => api.get('/barcode/', { params }),
  get:           (id)     => api.get(`/barcode/${id}`),
  delete:        (id)     => api.delete(`/barcode/${id}`),
  addToInventory: (data)  => api.post('/inventory/products/add-from-barcode', data),
}

// ─────────────────────────────────────────────────────────────
// INVENTORY
// ─────────────────────────────────────────────────────────────
export const inventoryAPI = {
  dashboard:       ()         => api.get('/inventory/dashboard'),
  listProducts:    (params)   => api.get('/inventory/products', { params }),
  createProduct:   (data)     => api.post('/inventory/products', data),
  updateStock:     (id, qty)  => api.patch(`/inventory/products/${id}/stock?quantity=${qty}`),
  runExpiryCheck:  ()         => api.post('/inventory/expiry/run-check'),
  listExpiryAlerts:(params)   => api.get('/inventory/expiry/alerts', { params }),
  resolveAlert:    (id)       => api.patch(`/inventory/expiry/alerts/${id}/resolve`),
  runDeadStock:    ()         => api.post('/inventory/dead-stock/run-analysis'),
  listDeadStock:   (params)   => api.get('/inventory/dead-stock', { params }),
}

// ─────────────────────────────────────────────────────────────
// AI COPILOT
// ─────────────────────────────────────────────────────────────
export const copilotAPI = {
  chat:         (messages, context = null) =>
                  api.post('/copilot/chat', { messages, context }),
  getContext:   () => api.get('/copilot/context'),
  getHistory:   () => api.get('/copilot/history'),
  clearHistory: () => api.delete('/copilot/history'),
  runAction:    (action, payload = {}) =>
                  api.post('/copilot/action', { action, payload }),
}

// ─────────────────────────────────────────────────────────────
// BARCODE ACTIVATION (legacy alias kept for backward compat)
// ─────────────────────────────────────────────────────────────
export const barcodeActivationAPI = {
  activate:      (invoiceId, barcodeRecordId) =>
                   api.post('/barcode/activate-product', {
                     invoice_id: invoiceId,
                     barcode_record_id: barcodeRecordId,
                   }),
  liveStatus:    (invoiceId) => api.get(`/detection/live-status/${invoiceId}`),
  switchProduct: (data)      => api.post('/detection/switch-product', data),
  finalize:      (invoiceId) => api.post(`/detection/finalize/${invoiceId}`),
}


export const mobileCameraAPI = {
  createSession: () =>
    api.post('/mobile-camera/session'),

  sessionStatus: (sessionId) =>
    api.get(`/mobile-camera/session/${sessionId}/status`),

  closeSession: (sessionId) =>
    api.delete(`/mobile-camera/session/${sessionId}`)
}


export default api
