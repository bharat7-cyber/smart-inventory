import { useState, useEffect } from 'react'
import { inventoryAPI } from '../services/api'
import toast from 'react-hot-toast'
import { AlertTriangle, CheckCircle, RefreshCw, Loader2, Clock } from 'lucide-react'
import { format, differenceInDays } from 'date-fns'

export default function ExpiryPage() {
  const [alerts,  setAlerts]  = useState([])
  const [filter,  setFilter]  = useState('all')  // all | expiring_soon | expired
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)

  const load = async () => {
    setLoading(true)
    try {
      const params = {}
      if (filter !== 'all') params.alert_type = filter
      const { data } = await inventoryAPI.listExpiryAlerts(params)
      setAlerts(data)
    } catch { toast.error('Failed to load alerts') }
    finally { setLoading(false) }
  }

  useEffect(() => { load() }, [filter])

  const runCheck = async () => {
    setRunning(true)
    try {
      const { data } = await inventoryAPI.runExpiryCheck()
      toast.success(`Expiry check complete — ${data.new_alerts} new alerts`)
      load()
    } catch { toast.error('Check failed') }
    finally { setRunning(false) }
  }

  const resolve = async (id) => {
    try {
      await inventoryAPI.resolveAlert(id)
      toast.success('Alert resolved')
      load()
    } catch { toast.error('Failed to resolve') }
  }

  const expired      = alerts.filter(a => a.alert_type === 'expired')
  const expiringSoon = alerts.filter(a => a.alert_type === 'expiring_soon')

  return (
    <div>
      <div className="page-header flex items-center justify-between">
        <div>
          <h1 className="page-title">Expiry Tracking</h1>
          <p className="page-subtitle">Monitor products approaching or past expiry dates</p>
        </div>
        <button onClick={runCheck} disabled={running} className="btn-primary">
          {running ? <Loader2 size={14} className="animate-spin"/> : <RefreshCw size={14}/>}
          Run Expiry Check
        </button>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-2 gap-4 mb-6">
        <div className="stat-card border-yellow-500/20">
          <div className="w-8 h-8 bg-yellow-500/10 rounded-lg flex items-center justify-center mb-2">
            <Clock size={15} className="text-yellow-400"/>
          </div>
          <p className="stat-value text-yellow-400">{expiringSoon.length}</p>
          <p className="stat-label">Expiring Soon (≤30 days)</p>
        </div>
        <div className="stat-card border-red-500/20">
          <div className="w-8 h-8 bg-red-500/10 rounded-lg flex items-center justify-center mb-2">
            <AlertTriangle size={15} className="text-red-400"/>
          </div>
          <p className="stat-value text-red-400">{expired.length}</p>
          <p className="stat-label">Already Expired</p>
        </div>
      </div>

      {/* Filter Tabs */}
      <div className="flex gap-2 mb-4">
        {['all','expiring_soon','expired'].map(f => (
          <button
            key={f}
            onClick={() => setFilter(f)}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-all
              ${filter === f ? 'bg-brand-600/20 text-brand-400 border border-brand-600/30' : 'text-ink-muted hover:text-ink'}`}
          >
            {f === 'all' ? 'All Alerts' : f === 'expiring_soon' ? '⚠ Expiring Soon' : '✕ Expired'}
          </button>
        ))}
      </div>

      {/* Alerts List */}
      <div className="table-container">
        <table>
          <thead>
            <tr>
              <th>Product</th>
              <th>Expiry Date</th>
              <th>Days Remaining</th>
              <th>Status</th>
              <th>Alert Since</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {loading
              ? Array(4).fill(0).map((_,i) => <tr key={i}><td colSpan={6}><div className="skeleton h-4 w-full"/></td></tr>)
              : alerts.length === 0
                ? <tr><td colSpan={6} className="text-center text-ink-muted py-8">No alerts</td></tr>
                : alerts.map(a => {
                    const isExpired = a.alert_type === 'expired'
                    return (
                      <tr key={a.id}>
                        <td className="font-medium">{a.product_name}</td>
                        <td className="font-mono text-xs">{format(new Date(a.expiry_date), 'dd MMM yyyy')}</td>
                        <td>
                          <span className={`font-mono font-bold ${isExpired ? 'text-red-400' : 'text-yellow-400'}`}>
                            {isExpired ? `${Math.abs(a.days_remaining)}d ago` : `${a.days_remaining}d`}
                          </span>
                        </td>
                        <td>
                          {isExpired
                            ? <span className="badge-red">Expired</span>
                            : <span className="badge-yellow">Expiring Soon</span>
                          }
                        </td>
                        <td className="text-xs text-ink-muted">{format(new Date(a.created_at), 'dd MMM yy')}</td>
                        <td>
                          <button
                            onClick={() => resolve(a.id)}
                            className="flex items-center gap-1 text-xs text-brand-400 hover:text-brand-300"
                          >
                            <CheckCircle size={12}/> Resolve
                          </button>
                        </td>
                      </tr>
                    )
                  })
            }
          </tbody>
        </table>
      </div>
    </div>
  )
}
