import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { useDropzone } from 'react-dropzone'
import { invoiceAPI } from '../services/api'
import toast from 'react-hot-toast'
import {
  Upload, FileText, Plus, Trash2, CheckCircle,
  Clock, AlertCircle, ChevronRight, Loader2, Scan
} from 'lucide-react'
import { format } from 'date-fns'

const STATUS_BADGE = {
  pending:  <span className="badge-yellow">Pending</span>,
  verified: <span className="badge-green">Verified</span>,
  partial:  <span className="badge-blue">Partial</span>,
  failed:   <span className="badge-red">Failed</span>,
}

export default function InvoicePage() {
  const [invoices, setInvoices] = useState([])
  const [loading,  setLoading]  = useState(true)
  const [tab, setTab]           = useState('list')  // list | ocr | manual
  const navigate = useNavigate()

  const load = async () => {
    setLoading(true)
    try { const { data } = await invoiceAPI.list(); setInvoices(data) }
    catch { toast.error('Failed to load invoices') }
    finally { setLoading(false) }
  }
  useEffect(() => { load() }, [])

  return (
    <div>
      <div className="page-header flex items-center justify-between">
        <div>
          <h1 className="page-title">Invoices</h1>
          <p className="page-subtitle">Upload, scan OCR, and manage delivery invoices</p>
        </div>
        <div className="flex gap-2">
          <button onClick={() => setTab('ocr')}    className={`btn-secondary text-xs ${tab==='ocr' ?'border-brand-600':''}`}>
            <Scan size={13}/> OCR Upload
          </button>
          <button onClick={() => setTab('manual')} className={`btn-secondary text-xs ${tab==='manual'?'border-brand-600':''}`}>
            <Plus size={13}/> Manual
          </button>
        </div>
      </div>

      {tab === 'ocr'    && <OCRUploadPanel onDone={() => { setTab('list'); load() }} />}
      {tab === 'manual' && <ManualInvoicePanel onDone={() => { setTab('list'); load() }} />}

      {/* Invoice List */}
      <div className="table-container mt-4">
        <table>
          <thead>
            <tr>
              <th>Invoice #</th>
              <th>Supplier</th>
              <th>Items</th>
              <th>Status</th>
              <th>Created</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {loading
              ? Array(5).fill(0).map((_,i) => (
                  <tr key={i}><td colSpan={6}><div className="skeleton h-4 w-full" /></td></tr>
                ))
              : invoices.length === 0
                ? <tr><td colSpan={6} className="text-center text-ink-muted py-8">No invoices yet</td></tr>
                : invoices.map(inv => (
                    <tr key={inv.id}>
                      <td className="font-mono text-xs text-brand-400">{inv.invoice_number}</td>
                      <td>{inv.supplier_name || <span className="text-ink-muted">—</span>}</td>
                      <td>{inv.items?.length ?? 0} items</td>
                      <td>{STATUS_BADGE[inv.status] || inv.status}</td>
                      <td className="text-ink-muted text-xs">{format(new Date(inv.created_at), 'dd MMM yyyy')}</td>
                      <td>
                        {inv.status === 'pending' && (
                          <button
                            onClick={() => navigate(`/verification/${inv.id}`)}
                            className="flex items-center gap-1 text-xs text-brand-400 hover:text-brand-300"
                          >
                            Verify <ChevronRight size={12} />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))
            }
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── OCR Upload Panel ───────────────────────────────────────────
function OCRUploadPanel({ onDone }) {
  const [file,     setFile]    = useState(null)
  const [preview,  setPreview] = useState(null)
  const [ocrResult,setOcr]    = useState(null)
  const [invoiceNo,setInvNo]  = useState('')
  const [supplier, setSupp]   = useState('')
  const [step,     setStep]   = useState(1)  // 1=upload 2=review 3=saving
  const [loading,  setLoading]= useState(false)

  const onDrop = useCallback(accepted => {
    if (!accepted[0]) return
    setFile(accepted[0])
    setPreview(URL.createObjectURL(accepted[0]))
    setStep(1)
    setOcr(null)
  }, [])
  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop, accept: { 'image/*': [] }, maxFiles: 1
  })

  const runOCR = async () => {
    if (!file) return
    setLoading(true)
    try {
      const { data } = await invoiceAPI.ocr(file)
      setOcr(data)
      setStep(2)
    } catch (err) {
      toast.error(err.response?.data?.detail || 'OCR failed')
    } finally { setLoading(false) }
  }

  const saveInvoice = async () => {
    if (!invoiceNo) { toast.error('Invoice number required'); return }
    setLoading(true)
    try {
      await invoiceAPI.uploadSave(file, invoiceNo, supplier)
      toast.success('Invoice saved!')
      onDone()
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Save failed')
    } finally { setLoading(false) }
  }

  return (
    <div className="card mb-4">
      <h3 className="font-display font-semibold text-sm text-ink mb-4 flex items-center gap-2">
        <Scan size={15} className="text-brand-400" /> OCR Invoice Upload
      </h3>

      {/* Step 1: Drop */}
      <div
        {...getRootProps()}
        className={`border-2 border-dashed rounded-xl p-8 text-center cursor-pointer transition-all mb-4
          ${isDragActive ? 'border-brand-500 bg-brand-600/5' : 'border-surface-4 hover:border-surface-5'}`}
      >
        <input {...getInputProps()} />
        {preview
          ? <img src={preview} alt="preview" className="max-h-40 mx-auto rounded-lg object-contain" />
          : <>
              <Upload size={28} className="mx-auto text-ink-muted mb-2" />
              <p className="text-sm text-ink-muted">
                {isDragActive ? 'Drop here…' : 'Drag & drop invoice image, or click'}
              </p>
            </>
        }
      </div>

      {file && step === 1 && (
        <button onClick={runOCR} disabled={loading} className="btn-primary">
          {loading ? <Loader2 size={15} className="animate-spin" /> : <Scan size={15} />}
          {loading ? 'Processing OCR…' : 'Extract with OCR'}
        </button>
      )}

      {/* Step 2: Review */}
      {step === 2 && ocrResult && (
        <div className="mt-4 space-y-4">
          <div className="code-block max-h-32 overflow-y-auto">{ocrResult.raw_text}</div>
          <div>
            <p className="text-xs text-ink-muted mb-2">Extracted Items ({ocrResult.extracted_items.length})</p>
            <div className="space-y-1">
              {ocrResult.extracted_items.map((item, i) => (
                <div key={i} className="flex justify-between text-sm bg-surface-3 rounded px-3 py-1.5">
                  <span>{item.product_name}</span>
                  <span className="font-mono text-brand-400">×{item.expected_qty}</span>
                </div>
              ))}
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-ink-muted mb-1">Invoice Number *</label>
              <input className="input" value={invoiceNo} onChange={e=>setInvNo(e.target.value)} placeholder="INV-001" />
            </div>
            <div>
              <label className="block text-xs text-ink-muted mb-1">Supplier</label>
              <input className="input" value={supplier} onChange={e=>setSupp(e.target.value)} placeholder="Supplier name" />
            </div>
          </div>
          <button onClick={saveInvoice} disabled={loading} className="btn-primary">
            {loading ? <Loader2 size={15} className="animate-spin" /> : <CheckCircle size={15} />}
            Save Invoice
          </button>
        </div>
      )}
    </div>
  )
}

// ── Manual Invoice Panel ───────────────────────────────────────
function ManualInvoicePanel({ onDone }) {
  const [invoiceNo, setInvNo]  = useState('')
  const [supplier,  setSupp]   = useState('')
  const [items, setItems]      = useState([{ product_name: '', expected_qty: '' }])
  const [loading, setLoading]  = useState(false)

  const addItem    = () => setItems(p => [...p, { product_name: '', expected_qty: '' }])
  const removeItem = (i) => setItems(p => p.filter((_,j) => j !== i))
  const updateItem = (i, k, v) => setItems(p => p.map((item, j) => j === i ? { ...item, [k]: v } : item))

  const save = async () => {
    if (!invoiceNo) { toast.error('Invoice number required'); return }
    const validItems = items.filter(it => it.product_name && it.expected_qty)
    if (!validItems.length) { toast.error('Add at least one item'); return }
    setLoading(true)
    try {
      await invoiceAPI.createManual({
        invoice_number: invoiceNo,
        supplier_name: supplier,
        items: validItems.map(it => ({ ...it, expected_qty: parseInt(it.expected_qty) })),
      })
      toast.success('Invoice created!')
      onDone()
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to create invoice')
    } finally { setLoading(false) }
  }

  return (
    <div className="card mb-4">
      <h3 className="font-display font-semibold text-sm text-ink mb-4 flex items-center gap-2">
        <Plus size={15} className="text-brand-400" /> Manual Invoice
      </h3>
      <div className="grid grid-cols-2 gap-3 mb-4">
        <div>
          <label className="block text-xs text-ink-muted mb-1">Invoice Number *</label>
          <input className="input" value={invoiceNo} onChange={e=>setInvNo(e.target.value)} placeholder="INV-001" />
        </div>
        <div>
          <label className="block text-xs text-ink-muted mb-1">Supplier</label>
          <input className="input" value={supplier} onChange={e=>setSupp(e.target.value)} placeholder="Supplier name" />
        </div>
      </div>

      <div className="space-y-2 mb-3">
        {items.map((item, i) => (
          <div key={i} className="flex gap-2 items-center">
            <input
              className="input flex-1"
              placeholder="Product name"
              value={item.product_name}
              onChange={e => updateItem(i, 'product_name', e.target.value)}
            />
            <input
              className="input w-24"
              type="number"
              placeholder="Qty"
              value={item.expected_qty}
              onChange={e => updateItem(i, 'expected_qty', e.target.value)}
            />
            <button onClick={() => removeItem(i)} className="text-ink-muted hover:text-red-400 transition-colors">
              <Trash2 size={14} />
            </button>
          </div>
        ))}
      </div>

      <div className="flex gap-2">
        <button onClick={addItem} className="btn-secondary text-xs"><Plus size={13}/> Add Item</button>
        <button onClick={save} disabled={loading} className="btn-primary text-xs">
          {loading ? <Loader2 size={13} className="animate-spin"/> : <CheckCircle size={13}/>}
          Save Invoice
        </button>
      </div>
    </div>
  )
}
