import { useState, useEffect, useCallback } from 'react'
import { useDropzone } from 'react-dropzone'
import { barcodeAPI } from '../services/api'
import toast from 'react-hot-toast'
import { Upload, QrCode, Plus, Trash2, Loader2, Package, ImageIcon, Layers } from 'lucide-react'
import { format } from 'date-fns'

export default function BarcodePage() {
  const [records, setRecords] = useState([])
  const [loading, setLoading] = useState(true)
  const [tab, setTab]         = useState('list')  // list | scan | manual
  const [activeRecord, setActiveRecord] = useState(null)

  const load = async () => {
    setLoading(true)
    try { 
      const { data } = await barcodeAPI.list()
      setRecords(data || []) 
    }
    catch { 
      toast.error('Failed to load records') 
    }
    finally { 
      setLoading(false) 
    }
  }
  
  useEffect(() => { 
    load() 
  }, [])

  const deleteRecord = async (id) => {
    try { 
      await barcodeAPI.delete(id)
      toast.success('Deleted')
      load() 
    }
    catch { 
      toast.error('Delete failed') 
    }
  }

  const handleOpenIntake = (record) => {
    setActiveRecord(record)
  }

  return (
    <div>
      <div className="page-header flex items-center justify-between mb-6">
        <div>
          <h1 className="page-title">Barcode Scanner</h1>
          <p className="page-subtitle">Scan product barcodes and QR codes to extract metadata</p>
        </div>
        <div className="flex gap-2">
          <button onClick={() => setTab('list')} className={`btn-secondary text-xs ${tab==='list'?'border-brand-600 bg-brand-50':''}`}>
            Record Log
          </button>
          <button onClick={() => setTab('scan')} className={`btn-secondary text-xs ${tab==='scan'?'border-brand-600 bg-brand-50':''}`}>
            <QrCode size={13}/> Scan Image
          </button>
          <button onClick={() => setTab('manual')} className={`btn-secondary text-xs ${tab==='manual'?'border-brand-600 bg-brand-50':''}`}>
            <Plus size={13}/> Manual Entry
          </button>
        </div>
      </div>

      {tab === 'scan'   && <BarcodeScanPanel onRecordCreated={(rec) => { handleOpenIntake(rec); load() }} />}
      {tab === 'manual' && <BarcodeManualPanel onRecordCreated={(rec) => { handleOpenIntake(rec); load() }} />}

      {/* Records Table */}
      <div className="table-container bg-white shadow rounded-xl overflow-hidden mt-4">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="bg-surface-2 border-b border-surface-4 text-xs font-semibold text-ink-muted uppercase tracking-wider">
              <th className="p-4">Image</th>
              <th className="p-4">Barcode</th>
              <th className="p-4">Product Name</th>
              <th className="p-4">Brand</th>
              <th className="p-4">Category</th>
              <th className="p-4">Weight</th>
              <th className="p-4">Expiry Date</th>
              <th className="p-4">Scan Date</th>
              <th className="p-4">Action</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              Array(4).fill(0).map((_, i) => (
                <tr key={i} className="border-b border-surface-3">
                  <td colSpan={9} className="p-4">
                    <div className="skeleton h-5 w-full rounded" />
                  </td>
                </tr>
              ))
            ) : records.length === 0 ? (
              <tr>
                <td colSpan={9} className="text-center text-ink-muted py-12 text-sm">
                  No barcode records discovered.
                </td>
              </tr>
            ) : (
              records.map((r) => (
                <tr key={r.id} className="border-b border-surface-3 hover:bg-surface-1 transition-colors text-sm">
                  <td className="p-4">
                    {r.image_url ? (
                      <img src={r.image_url} alt="" className="w-10 h-10 object-cover rounded-lg border border-surface-4" />
                    ) : (
                      <div className="w-10 h-10 bg-surface-3 rounded-lg flex items-center justify-center text-ink-muted">
                        <ImageIcon size={16} />
                      </div>
                    )}
                  </td>
                  <td className="p-4 font-mono text-xs font-semibold text-brand-600">
                    {r.barcode_value || "—"}
                    {r.barcode_type && (
                      <span className="block text-[10px] text-ink-muted font-sans font-normal uppercase">
                        {r.barcode_type}
                      </span>
                    )}
                  </td>
                  <td className="p-4 font-medium text-ink">
                    {r.product_name || <span className="text-ink-muted">—</span>}
                  </td>
                  <td className="p-4 text-ink-muted">
                    {r.brand || "—"}
                  </td>
                  <td className="p-4">
                    {r.category ? (
                      <span className="px-2 py-1 text-xs bg-surface-3 rounded-md text-ink">
                        {r.category}
                      </span>
                    ) : "—"}
                  </td>
                  <td className="p-4 text-ink-muted font-mono text-xs">
                    {r.weight || "—"}
                  </td>
                  <td className="p-4 text-xs font-medium">
                    {r.expiry_date ? <ExpiryCell date={r.expiry_date} /> : <span className="text-ink-muted">—</span>}
                  </td>
                  <td className="p-4 text-xs text-ink-muted font-mono">
                    {r.scanned_at ? safeFormatDate(r.scanned_at, "dd MMM yy HH:mm") : "—"}
                  </td>
                  <td className="p-4">
                    <div className="flex items-center gap-3">
                      <button 
                        onClick={() => handleOpenIntake(r)} 
                        className="text-xs font-semibold text-brand-600 hover:text-brand-700 bg-brand-50 hover:bg-brand-100 px-2 py-1 rounded"
                      >
                        Intake
                      </button>
                      <button
                        onClick={() => deleteRecord(r.id)}
                        className="text-ink-muted hover:text-red-500 transition-colors"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {activeRecord && (
        <InventoryIntakeModal 
          record={activeRecord} 
          onClose={() => setActiveRecord(null)} 
          onSuccess={() => {
            setActiveRecord(null)
            load()
            if (typeof window !== 'undefined') {
              if (typeof window.refreshProductsTable === 'function') window.refreshProductsTable();
              if (typeof window.refreshExpiryTable === 'function') window.refreshExpiryTable();
              if (typeof window.refreshDeadStockTable === 'function') window.refreshDeadStockTable();
            }
          }}
        />
      )}
    </div>
  )
}

function safeFormatDate(dateStr, formatPattern) {
  if (!dateStr) return '—'
  const d = new Date(dateStr)
  if (isNaN(d.getTime())) return '—'
  return format(d, formatPattern)
}

function ExpiryCell({ date }) {
  if (!date) return <span className="text-ink-muted">—</span>
  const d = new Date(date)
  if (isNaN(d.getTime())) return <span className="text-ink-muted">—</span>
  const today = new Date()
  today.setHours(0,0,0,0)
  const diff = Math.floor((d - today) / 86400000)
  const cls = diff < 0 ? 'text-red-500 font-semibold' : diff <= 30 ? 'text-amber-500 font-semibold' : 'text-emerald-600'
  return (
    <span className={cls}>
      {format(d, 'dd/MM/yy')}
      {diff <= 30 && ` (${diff < 0 ? 'expired' : diff + 'd'})`}
    </span>
  )
}

function BarcodeScanPanel({ onRecordCreated }) {
  const [file,    setFile]   = useState(null)
  const [preview, setPreview]= useState(null)
  const [loading, setLoading]= useState(false)

  const onDrop = useCallback(accepted => {
    if (!accepted[0]) return
    setFile(accepted[0])
    setPreview(URL.createObjectURL(accepted[0]))
  }, [])
  
  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop, accept: { 'image/*': [] }, maxFiles: 1
  })

  const scan = async () => {
    if (!file) return
    setLoading(true)
    try {
      const { data } = await barcodeAPI.scan(file)
      toast.success('Barcode verified successfully.')
      if (data && data.length > 0) {
        onRecordCreated(data[0])
      }
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Scanning operation processing failed.')
    } finally { setLoading(false) }
  }

  return (
    <div className="card bg-white p-6 rounded-xl border border-surface-4 shadow-sm mb-6">
      <h3 className="font-semibold text-sm text-ink mb-4 flex items-center gap-2">
        <QrCode size={16} className="text-brand-500"/> Scan Uploaded File Image
      </h3>
      <div
        {...getRootProps()}
        className={`border-2 border-dashed rounded-xl p-8 text-center cursor-pointer transition-all mb-4
          ${isDragActive ? 'border-brand-500 bg-brand-50/50' : 'border-surface-4 hover:border-brand-400'}`}
      >
        <input {...getInputProps()} />
        {preview ? (
          <img src={preview} alt="barcode view" className="max-h-40 mx-auto rounded-lg object-contain" />
        ) : (
          <>
            <Upload size={32} className="mx-auto text-ink-muted mb-2" />
            <p className="text-sm text-ink-muted">Drag or click item files to register barcode mapping</p>
          </>
        )}
      </div>
      <div className="flex gap-2">
        <button onClick={scan} disabled={!file||loading} className="btn-primary flex items-center gap-2 px-4 py-2 bg-brand-600 text-white rounded-lg disabled:opacity-50 text-xs">
          {loading ? <Loader2 size={14} className="animate-spin"/> : <QrCode size={14}/>}
          {loading ? 'Scanning System Execution…' : 'Process Scan Request'}
        </button>
      </div>
    </div>
  )
}

function BarcodeManualPanel({ onRecordCreated }) {
  const [form, setForm]     = useState({
    barcode_value: '', barcode_type: 'EAN13', product_name: '',
    brand: '', category: '', weight: '', image_url: '',
    batch_number: '', manufacturing_date: '', expiry_date: ''
  })
  const [loading, setLoading] = useState(false)

  const save = async () => {
    if (!form.barcode_value) { toast.error('Valid barcode required'); return }
    setLoading(true)
    try {
      const { data } = await barcodeAPI.manual({
        ...form,
        manufacturing_date: form.manufacturing_date || null,
        expiry_date: form.expiry_date || null,
      })
      toast.success('Static structural record declared.')
      onRecordCreated(data)
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Persistence validation reject structural model format.')
    } finally { setLoading(false) }
  }

  const F = ({ label, k, type='text', placeholder }) => (
    <div>
      <label className="block text-xs text-ink-muted mb-1 font-medium">{label}</label>
      <input
        className="w-full px-3 py-2 border border-surface-4 rounded-lg focus:outline-none focus:border-brand-500 text-sm"
        type={type}
        placeholder={placeholder}
        value={form[k]}
        onChange={e => setForm(p => ({ ...p, [k]: e.target.value }))}
      />
    </div>
  )

  return (
    <div className="card bg-white p-6 rounded-xl border border-surface-4 shadow-sm mb-6">
      <h3 className="font-semibold text-sm text-ink mb-4 flex items-center gap-2">
        <Plus size={16} className="text-brand-500"/> Manual Key Registration
      </h3>
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-4 mb-4">
        <F label="Barcode Target *" k="barcode_value" placeholder="7613287818287" />
        <F label="Format Protocol" k="barcode_type" placeholder="EAN13, QR, CODE128" />
        <F label="Assigned Model Label" k="product_name" placeholder="Maggi Soup" />
        <F label="Brand Reference" k="brand" placeholder="Nestle" />
        <F label="Grouping Division Category" k="category" placeholder="Packaged Food" />
        <F label="Net Content Mass Spec" k="weight" placeholder="400g" />
        <F label="Digital Resource Media URL" k="image_url" placeholder="https://..." />
        <F label="Batch Sequence Track ID" k="batch_number" placeholder="B2026-X1" />
        <F label="Execution Manufacture Date" k="manufacturing_date" type="date" />
        <F label="Terminal Expiry Target Date" k="expiry_date" type="date" />
      </div>
      <button onClick={save} disabled={loading} className="btn-primary flex items-center gap-2 px-4 py-2 bg-brand-600 text-white rounded-lg text-xs">
        {loading ? <Loader2 size={14} className="animate-spin"/> : <Plus size={14}/>}
        Instantiate Structural Record
      </button>
    </div>
  )
}

function InventoryIntakeModal({ record, onClose, onSuccess }) {
  const [quantity, setQuantity] = useState(1)
  const [unitType, setUnitType] = useState('pcs') // Maintained state key naming convention
  const [submitting, setSubmitting] = useState(false)

  const units = ['pcs', 'box', 'dozen', 'carton', 'packet', 'bundle']

  const handleInflowSubmit = async (e) => {
    e.preventDefault()
    if (parseInt(quantity, 10) <= 0) {
      toast.error('Value quantity validation rejected bounds error.');
      return;
    }
    setSubmitting(true)
    try {
      // FIX: Changed data structural payload key from 'unit' to match backend 'unit_type' parameter
      await barcodeAPI.addToInventory({
        barcode_record_id: parseInt(record.id, 10),
        quantity: parseInt(quantity, 10),
        unit_type: unitType
      })
      toast.success('Physical warehouse balance state synchronization accepted.')
      onSuccess()
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Inflow transaction processing pipeline error.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="fixed inset-0 bg-black/50 backdrop-blur-sm flex items-center justify-center z-50 p-4">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-md overflow-hidden transform transition-all border border-surface-4 animate-in fade-in zoom-in duration-150">
        <div className="bg-surface-2 px-6 py-4 border-b border-surface-4 flex justify-between items-center">
          <h3 className="font-semibold text-base text-ink flex items-center gap-2">
            <Package size={18} className="text-brand-500" /> Stock Volume Intake Alignment Workflow
          </h3>
          <button type="button" onClick={onClose} className="text-ink-muted hover:text-ink text-sm font-medium">✕</button>
        </div>
        
        <form onSubmit={handleInflowSubmit} className="p-6 space-y-4">
          <div className="bg-surface-1 p-4 rounded-lg space-y-2 border border-surface-3 text-xs">
            <div className="flex justify-between"><span className="text-ink-muted font-medium">Designation Signature:</span> <span className="font-semibold text-ink">{record.product_name || `Product-${record.barcode_value}`}</span></div>
            <div className="flex justify-between"><span className="text-ink-muted font-medium">Verification Token:</span> <span className="font-mono text-brand-600 font-semibold">{record.barcode_value}</span></div>
            <div className="flex justify-between"><span className="text-ink-muted font-medium">Corporate Line:</span> <span className="text-ink font-medium">{record.brand || '—'}</span></div>
            <div className="flex justify-between"><span className="text-ink-muted font-medium">Global Classification:</span> <span className="text-ink font-medium">{record.category || '—'}</span></div>
            <div className="flex justify-between"><span className="text-ink-muted font-medium">Volumetric Measure:</span> <span className="text-ink font-medium">{record.weight || '—'}</span></div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-ink mb-1">Volume Incremental Allocation Quantity *</label>
            <input 
              type="number" 
              min="1"
              value={quantity}
              onChange={e => setQuantity(e.target.value)}
              className="w-full px-3 py-2 border border-surface-4 rounded-lg focus:outline-none focus:border-brand-500 font-mono text-sm"
              required
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-ink mb-1">Structural Packing Variant Representation *</label>
            <div className="grid grid-cols-3 gap-2">
              {units.map((u) => (
                <button
                  type="button"
                  key={u}
                  onClick={() => setUnitType(u)}
                  className={`px-3 py-2 text-xs font-medium border rounded-lg transition-all capitalize ${
                    unitType === u 
                      ? 'border-brand-500 bg-brand-50 text-brand-700 shadow-sm' 
                      : 'border-surface-4 bg-white text-ink-muted hover:border-surface-5'
                  }`}
                >
                  {u}
                </button>
              ))}
            </div>
          </div>

          <div className="flex gap-3 pt-2">
            <button 
              type="button" 
              onClick={onClose} 
              className="flex-1 px-4 py-2 border border-surface-4 text-ink-muted hover:bg-surface-2 rounded-lg text-xs font-medium transition-colors"
            >
              Cancel Allocation
            </button>
            <button 
              type="submit" 
              disabled={submitting}
              className="flex-1 px-4 py-2 bg-brand-600 text-white hover:bg-brand-700 rounded-lg text-xs font-semibold flex items-center justify-center gap-2 shadow-sm disabled:opacity-50 transition-colors"
            >
              {submitting ? <Loader2 size={14} className="animate-spin" /> : <Layers size={14} />}
              Commit Inventory Balances
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}