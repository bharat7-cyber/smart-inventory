/**
 * services/api.js
 * Axios instance with JWT interceptor and API endpoint routing.
 * All core network communications funnel through this module.
 */
import axios from 'axios'
import toast from 'react-hot-toast'

// Fallback to relative path if environment variables are not explicitly configured
const API_BASE_URL = import.meta.env?.VITE_API_BASE_URL || ''

const api = axios.create({
  baseURL: `${API_BASE_URL}/api`,
  timeout: 30000,
})

// ── Request interceptor — attach token ────────────────────────
// ── Request interceptor — attach token ────────────────────────
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')

  console.log('========== API REQUEST ==========')
  console.log('URL:', config.url)
  console.log('TOKEN:', token)

  if (token) {
    config.headers.Authorization = `Bearer ${token}`
    console.log('AUTH HEADER ADDED')
  } else {
    console.log('NO TOKEN FOUND')
  }

  return config
})

// ── Response interceptor — handle 401 & 500+ Errors ───────────
// ── Response interceptor — handle 401 & 500+ Errors ───────────
api.interceptors.request.use((config) => {
  const token = localStorage.getItem("token");

  console.log("TOKEN =", token);

  if (token) {
    config.headers = config.headers || {};
    config.headers["Authorization"] = `Bearer ${token}`;
  }

  console.log("FINAL HEADERS =", config.headers);

  return config;
});

// ─────────────────────────────────────────────────────────────
// AUTHENTICATION ENDPOINTS
// ─────────────────────────────────────────────────────────────
export const authAPI = {
  login:    (data) => api.post('/auth/login', data),
  register: (data) => api.post('/auth/register', data),
  me:       ()     => api.get('/auth/me'),
}

// ─────────────────────────────────────────────────────────────
// INVOICE MANAGEMENT ENDPOINTS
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
// COMPUTER VISION & DETECTION ENDPOINTS
// ─────────────────────────────────────────────────────────────
export const detectionAPI = {
  liveStatus:     (invoiceId) => api.get(`/detection/live-status/${invoiceId}`),
  activate:       (itemId)    => api.post(`/detection/activate/${itemId}`),
  switchProduct:  (data)      => api.post('/detection/switch-product', data),
  finalize:       (invoiceId) => api.post(`/detection/finalize/${invoiceId}`),
  listReports:    (params)    => api.get('/detection/reports/all', { params }),
  recordDetection: (data)     => api.post('/detection/record', data),

  // Edge-case single-frame snapshot processing fallback
  processFrame:   (itemId, file) => {
    const fd = new FormData(); fd.append('file', file)
    return api.post(`/detection/process-frame/${itemId}`, fd)
  },

  // Gracefully shuts down active streaming threads on the backend
  stopFeed: () => api.post('/detection/stop-feed'),

  /**
   * Generates the fully-qualified streaming network endpoint location.
   * This handles direct layout embedding via the HTML5 <img> element.
   * @param {string} cameraType - Hardware source target identity ('laptop', 'pi', or 'mobile')
   * @param {string} [sessionId] - Required when cameraType is 'mobile'
   * @returns {string} Fully qualified endpoint string
   */
  getVideoFeedUrl: (cameraType = 'laptop', sessionId = null) => {
    const base = API_BASE_URL || window.location.origin
    let url = `${base}/api/detection/video-feed?camera_type=${cameraType}`
    if (cameraType === 'mobile' && sessionId) {
      url += `&session_id=${encodeURIComponent(sessionId)}`
    }
    return url
  }
}

// ─────────────────────────────────────────────────────────────
// BARCODE ENDPOINTS
// ─────────────────────────────────────────────────────────────
export const barcodeAPI = {
  scan: (file) => {
    const fd = new FormData()
    fd.append('file', file)
    return api.post('/barcode/scan', fd)
  },

  manual: (data) => api.post('/barcode/manual', data),

  list: (params) => api.get('/barcode/', { params }),

  get: (id) => api.get(`/barcode/${id}`),

  delete: (id) => api.delete(`/barcode/${id}`),

  addToInventory: (data) =>
  api.post('/inventory/products/add-from-barcode', data)
}

// ─────────────────────────────────────────────────────────────
// INVENTORY LOGISTICS ENDPOINTS
// ─────────────────────────────────────────────────────────────
export const inventoryAPI = {
  dashboard:       ()       => api.get('/inventory/dashboard'),
  listProducts:    (params) => api.get('/inventory/products', { params }),
  createProduct:   (data)   => api.post('/inventory/products', data),
  updateStock:     (id, qty) => api.patch(`/inventory/products/${id}/stock?quantity=${qty}`),

  // Product Expiration Pipelines
  runExpiryCheck:   () => api.post('/inventory/expiry/run-check'),
  listExpiryAlerts:(params) => api.get('/inventory/expiry/alerts', { params }),
  resolveAlert:    (id)     => api.patch(`/inventory/expiry/alerts/${id}/resolve`),

  // Velocity Metrics / Dead-Stock Pipelines
  runDeadStock:    ()       => api.post('/inventory/dead-stock/run-analysis'),
  listDeadStock:   (params) => api.get('/inventory/dead-stock', { params }),
}

// ─────────────────────────────────────────────────────────────
// AI COPILOT ENDPOINTS
// ─────────────────────────────────────────────────────────────
export const copilotAPI = {
  /**
   * Send a message to the AI Copilot and receive a streaming or standard reply.
   * @param {Array} messages - Full conversation history [{role, content}]
   * @param {Object} context - Optional inventory context snapshot to inject
   * @returns {Promise} Axios response with { reply, intent, suggested_actions }
   */
  chat: (messages, context = null) =>
    api.post('/copilot/chat', { messages, context }),

  /**
   * Fetch a summarized inventory context snapshot for the copilot system prompt.
   * Returns current stock counts, alerts, dead stock summary, and pending invoices.
   */
  getContext: () => api.get('/copilot/context'),

  /**
   * Retrieve the saved conversation history for the current user session.
   */
  getHistory: () => api.get('/copilot/history'),

  /**
   * Clear the saved conversation history for the current user.
   */
  clearHistory: () => api.delete('/copilot/history'),

  /**
   * Submit a quick action command (e.g. "run expiry check", "flag dead stock").
   * @param {string} action - Action identifier string
   * @param {Object} payload - Optional parameters for the action
   */
  runAction: (action, payload = {}) =>
    api.post('/copilot/action', { action, payload }),
}


export const barcodeActivationAPI = {

  activate: (invoiceId, barcodeRecordId) =>
    api.post('/barcode/activate-product', {
      invoice_id: invoiceId,
      barcode_record_id: barcodeRecordId
    }),

  liveStatus: (invoiceId) =>
    api.get(`/detection/live-status/${invoiceId}`),

  switchProduct: (data) =>
    api.post('/detection/switch-product', data),

  finalize: (invoiceId) =>
    api.post(`/detection/finalize/${invoiceId}`)
}

// ─────────────────────────────────────────────────────────────
// MOBILE CAMERA SESSION ENDPOINTS
// ─────────────────────────────────────────────────────────────
export const mobileCameraAPI = {
  /**
   * Reserve a session slot on the backend. Returns { session_id, pairing_url }.
   * The desktop shows pairing_url as a QR code so the phone can open it.
   */
  createSession: () => api.post('/mobile-camera/session'),

  /**
   * Tell the backend the mobile feed is no longer needed.
   * @param {string} sessionId
   */
  closeSession: (sessionId) => api.delete(`/mobile-camera/session/${sessionId}`),

  /**
   * Poll for phone connection status.
   * Returns { session_id, active, phone_connected, has_frame, last_seen_ago_s }
   * @param {string} sessionId
   */
  sessionStatus: (sessionId) => api.get(`/mobile-camera/session/${sessionId}/status`),
}


export default api
