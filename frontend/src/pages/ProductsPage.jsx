import { useState, useEffect } from 'react'
import { inventoryAPI } from '../services/api'
import toast from 'react-hot-toast'
import { Package, Plus, Loader2, TrendingUp, TrendingDown } from 'lucide-react'
import { format } from 'date-fns'

export default function ProductsPage() {
  const [products, setProducts] = useState([])
  const [loading,  setLoading]  = useState(true)
  const [showForm, setShowForm] = useState(false)
  const [form, setForm]         = useState({ name: '', category: '', unit_type: 'pcs', current_stock: 0 })
  const [saving, setSaving]     = useState(false)

  const load = async () => {
    setLoading(true)
    try { 
      const { data } = await inventoryAPI.listProducts()
      setProducts(data || []) 
    }
    catch { 
      toast.error('Failed to load products') 
    }
    finally { 
      setLoading(false) 
    }
  }

  useEffect(() => { 
    load()
    if (typeof window !== 'undefined') {
      window.refreshProductsTable = load;
    }
    return () => {
      if (typeof window !== 'undefined') {
        window.refreshProductsTable = undefined;
      }
    }
  }, [])

  const save = async () => {
    if (!form.name) { toast.error('Product name required'); return }
    setSaving(true)
    try {
      await inventoryAPI.createProduct({ ...form, current_stock: parseInt(form.current_stock, 10) || 0 })
      toast.success('Product created')
      setShowForm(false)
      setForm({ name: '', category: '', unit_type: 'pcs', current_stock: 0 })
      load()
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to create')
    } finally { 
      setSaving(false) 
    }
  }

  const adjustStock = async (id, delta) => {
    try {
      await inventoryAPI.updateStock(id, delta)
      toast.success('Stock adjusted')
      load()
    } catch {
      toast.error('Failed to adjust stock')
    }
  }

  return (
    <div>
      <div className="page-header flex items-center justify-between mb-6">
        <div>
          <h1 className="page-title text-brand-600">Product Inventory</h1>
          <p className="page-subtitle">Master records of tracked product entities and stock states</p>
        </div>
        <button onClick={() => setShowForm(!showForm)} className="btn-primary flex items-center gap-2 text-xs">
          <Plus size={14}/> {showForm ? 'Hide Form' : 'Add New Product'}
        </button>
      </div>

      {showForm && (
        <div className="card bg-white p-6 rounded-xl border border-surface-4 shadow-sm mb-6 max-w-xl">
          <h3 className="font-semibold text-sm mb-4">Create Core Product</h3>
          <div className="grid grid-cols-2 gap-4 mb-4">
            <div>
              <label className="block text-xs text-ink-muted mb-1">Product Designation Name *</label>
              <input
                className="w-full px-3 py-2 border border-surface-4 rounded-lg focus:outline-none focus:border-brand-500 text-sm"
                value={form.name}
                onChange={e => setForm(p => ({ ...p, name: e.target.value }))}
                placeholder="e.g. Maggi Soup"
              />
            </div>
            <div>
              <label className="block text-xs text-ink-muted mb-1">Classification Category</label>
              <input
                className="w-full px-3 py-2 border border-surface-4 rounded-lg focus:outline-none focus:border-brand-500 text-sm"
                value={form.category}
                onChange={e => setForm(p => ({ ...p, category: e.target.value }))}
                placeholder="e.g. Food"
              />
            </div>
            <div>
              <label className="block text-xs text-ink-muted mb-1">Packing Configuration</label>
              <select
                className="w-full px-3 py-2 border border-surface-4 rounded-lg focus:outline-none focus:border-brand-500 text-sm bg-white"
                value={form.unit_type}
                onChange={e => setForm(p => ({ ...p, unit_type: e.target.value }))}
              >
                <option value="pcs">Pieces (pcs)</option>
                <option value="box">Box</option>
                <option value="dozen">Dozen</option>
                <option value="carton">Carton</option>
                <option value="packet">Packet</option>
                <option value="bundle">Bundle</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-ink-muted mb-1">Initial Balance Stock</label>
              <input
                type="number"
                className="w-full px-3 py-2 border border-surface-4 rounded-lg focus:outline-none focus:border-brand-500 text-sm font-mono"
                value={form.current_stock}
                onChange={e => setForm(p => ({ ...p, current_stock: e.target.value }))}
              />
            </div>
          </div>
          <button onClick={save} disabled={saving} className="btn-primary text-xs px-4 py-2 bg-brand-600 text-white rounded-lg flex items-center gap-2">
            {saving && <Loader2 size={12} className="animate-spin"/>}
            Instantiate Master Record
          </button>
        </div>
      )}

      <div className="table-container bg-white shadow rounded-xl overflow-hidden">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="bg-surface-2 border-b border-surface-4 text-xs font-semibold text-ink-muted uppercase">
              <th className="p-4">Identified SKU Name</th>
              <th className="p-4">Category</th>
              <th className="p-4">Packaging Protocol</th>
              <th className="p-4">Current Stock Balance</th>
              <th className="p-4">Last Delta Event</th>
              <th className="p-4">Manual Adjustment</th>
            </tr>
          </thead>
          <tbody className="text-sm">
            {loading ? (
              Array(3).fill(0).map((_, i) => (
                <tr key={i} className="border-b border-surface-3"><td colSpan={6} className="p-4"><div className="skeleton h-5 w-full rounded"/></td></tr>
              ))
            ) : products.length === 0 ? (
              <tr><td colSpan={6} className="text-center py-12 text-ink-muted">No localized products committed.</td></tr>
            ) : (
              products.map(p => (
                <tr key={p.id} className="border-b border-surface-3 hover:bg-surface-1">
                  <td className="p-4 font-medium text-ink">{p.name}</td>
                  <td className="p-4 text-ink-muted">{p.category || '—'}</td>
                  <td className="p-4"><span className="px-2 py-0.5 bg-surface-3 rounded text-xs uppercase font-medium">{p.unit_type || p.unit || 'pcs'}</span></td>
                  <td className="p-4 font-mono font-bold text-ink">
                    <span className={p.current_stock === 0 ? 'text-red-500' : p.current_stock < 10 ? 'text-amber-500' : 'text-emerald-600'}>
                      {p.current_stock}
                    </span>
                  </td>
                  <td className="p-4 text-xs text-ink-muted">
                    {p.last_sold_date ? safeFormatProductDate(p.last_sold_date, 'dd MMM yy') : 'Never'}
                  </td>
                  <td className="p-4">
                    <div className="flex items-center gap-1">
                      <button onClick={() => adjustStock(p.id, -1)} className="w-7 h-7 rounded-md bg-surface-2 hover:bg-red-50 hover:text-red-600 flex items-center justify-center border border-surface-4 transition-all">
                        <TrendingDown size={13}/>
                      </button>
                      <button onClick={() => adjustStock(p.id, 1)} className="w-7 h-7 rounded-md bg-surface-2 hover:bg-brand-50 hover:text-brand-600 flex items-center justify-center border border-surface-4 transition-all">
                        <TrendingUp size={13}/>
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function safeFormatProductDate(dateStr, formatPattern) {
  if (!dateStr) return 'Never'
  const d = new Date(dateStr)
  if (isNaN(d.getTime())) return 'Never'
  return format(d, formatPattern)
}