import { useState, useEffect } from 'react'
import { inventoryAPI } from '../services/api'
import toast from 'react-hot-toast'
import { Archive, RefreshCw, Loader2, TrendingDown } from 'lucide-react'
import { format } from 'date-fns'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell } from 'recharts'

export default function DeadStockPage() {
  const [items,   setItems]   = useState([])
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const [onlyDead,setOnlyDead]= useState(false)

  const load = async () => {
    setLoading(true)
    try {
      const { data } = await inventoryAPI.listDeadStock({ only_dead: onlyDead })
      setItems(data || [])
    } catch { toast.error('Failed to load') }
    finally { setLoading(false) }
  }

  useEffect(() => { 
    load() 
    if (typeof window !== 'undefined') {
      window.refreshDeadStockTable = load;
    }
    return () => {
      if (typeof window !== 'undefined') {
        window.refreshDeadStockTable = undefined;
      }
    }
  }, [onlyDead])

  const runAnalysis = async () => {
    setRunning(true)
    try {
      const { data } = await inventoryAPI.runDeadStock()
      toast.success(`Analysis complete — ${data.newly_flagged || 0} newly flagged`)
      load()
    } catch { toast.error('Analysis failed') }
    finally { setRunning(false) }
  }

  const deadItems = items.filter(i => i.is_dead_stock)
  const chartData = [...items]
    .sort((a,b) => b.days_inactive - a.days_inactive)
    .slice(0, 8)

  return (
    <div className="space-y-6">
      <div className="page-header flex items-center justify-between">
        <div>
          <h1 className="page-title text-amber-600">Dead Stock Inventory Metrics</h1>
          <p className="page-subtitle">Products without conversion turnover cycles detected</p>
        </div>
        <button onClick={runAnalysis} disabled={running} className="btn-primary text-xs flex items-center gap-2">
          {running ? <Loader2 size={13} className="animate-spin"/> : <RefreshCw size={13}/>}
          Compute Active Metrics
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="card bg-white p-4 rounded-xl border border-surface-4 lg:col-span-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-muted mb-4">Top Inactive Stock Segments</h3>
          <div className="h-48 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <XAxis dataKey="product_name" stroke="#94a3b8" fontSize={10} tickLine={false} />
                <YAxis stroke="#94a3b8" fontSize={10} tickLine={false} unit="d" />
                <Tooltip cursor={{ fill: '#f8fafc' }} />
                <Bar dataKey="days_inactive" radius={[4, 4, 0, 0]}>
                  {chartData.map((entry, index) => (
                    <Cell key={`cell-${index}`} fill={entry.is_dead_stock ? '#ef4444' : '#3b82f6'} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="card bg-white p-6 rounded-xl border border-surface-4 flex flex-col justify-center text-center">
          <TrendingDown className="mx-auto text-red-500 mb-2" size={32} />
          <h4 className="text-2xl font-bold text-ink">{deadItems.length}</h4>
          <p className="text-xs text-ink-muted mt-1 uppercase font-semibold">Total Flagged Dead Items</p>
          <label className="flex items-center justify-center gap-2 mt-4 text-xs font-medium cursor-pointer">
            <input type="checkbox" checked={onlyDead} onChange={e => setOnlyDead(e.target.checked)} className="rounded text-brand-600 focus:ring-brand-500" />
            Filter Dead Stock Entries Only
          </label>
        </div>
      </div>

      <div className="table-container bg-white shadow rounded-xl overflow-hidden">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="bg-surface-2 border-b border-surface-4 text-xs font-semibold text-ink-muted uppercase">
              <th className="p-4">Product Name</th>
              <th className="p-4">Days Inactive</th>
              <th className="p-4">Last Logged Movement</th>
              <th className="p-4">Status Flag</th>
              <th className="p-4">Analysis Evaluated</th>
            </tr>
          </thead>
          <tbody className="text-sm">
            {loading ? (
              Array(4).fill(0).map((_,i) => <tr key={i}><td colSpan={5} className="p-4"><div className="skeleton h-4 w-full rounded"/></td></tr>)
            ) : items.length === 0 ? (
              <tr><td colSpan={5} className="text-center text-ink-muted py-8">No data available. Run analysis metrics first.</td></tr>
            ) : (
              items.map(item => (
                <tr key={item.id} className="border-b border-surface-3 hover:bg-surface-1">
                  <td className="p-4 font-medium text-ink">{item.product_name}</td>
                  <td className="p-4 font-mono font-bold">
                    <span className={item.days_inactive >= 30 ? 'text-red-500' : 'text-ink'}>
                      {item.days_inactive}d
                    </span>
                  </td>
                  <td className="p-4 text-xs text-ink-muted">
                    {item.last_movement ? safeFormatDeadStockDate(item.last_movement, 'dd MMM yyyy') : 'Never'}
                  </td>
                  <td className="p-4">
                    {item.is_dead_stock ? (
                      <span className="px-2 py-0.5 bg-red-100 text-red-700 text-xs rounded font-medium">Dead Stock</span>
                    ) : (
                      <span className="px-2 py-0.5 bg-emerald-100 text-emerald-700 text-xs rounded font-medium">Active</span>
                    )}
                  </td>
                  <td className="p-4 text-xs text-ink-muted">
                    {item.flagged_at ? safeFormatDeadStockDate(item.flagged_at, 'dd MMM yy') : '—'}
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

function safeFormatDeadStockDate(dateStr, formatPattern) {
  if (!dateStr) return '—'
  const d = new Date(dateStr)
  if (isNaN(d.getTime())) return '—'
  return format(d, formatPattern)
}