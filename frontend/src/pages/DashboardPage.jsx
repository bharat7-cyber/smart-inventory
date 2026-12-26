import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { inventoryAPI, detectionAPI } from '../services/api'
import {
  Package, FileText, CheckCircle, Archive,
  AlertTriangle, Clock, Activity, TrendingUp, RefreshCw
} from 'lucide-react'
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer,
  PieChart, Pie, Cell, Legend
} from 'recharts'
import toast from 'react-hot-toast'
import { format } from 'date-fns'

const PIE_COLORS = ['#25a266', '#f59e0b', '#ef4444', '#3b82f6']

export default function DashboardPage() {
  const [stats,   setStats]   = useState(null)
  const [reports, setReports] = useState([])
  const [loading, setLoading] = useState(true)
  const navigate = useNavigate()

  const load = async () => {
    setLoading(true)
    try {
      const [s, r] = await Promise.all([
        inventoryAPI.dashboard(),
        detectionAPI.listReports({ limit: 6 }),
      ])
      setStats(s.data)
      setReports(r.data)
    } catch { toast.error('Failed to load dashboard') }
    finally { setLoading(false) }
  }

  useEffect(() => { load() }, [])

  const STAT_CARDS = stats ? [
    { label: 'Total Products',     value: stats.total_products,        icon: Package,       color: 'text-blue-400',   bg: 'bg-blue-400/10' },
    { label: 'Total Invoices',     value: stats.total_invoices,        icon: FileText,      color: 'text-purple-400', bg: 'bg-purple-400/10' },
    { label: 'Verified Deliveries',value: stats.total_verified,        icon: CheckCircle,   color: 'text-brand-400',  bg: 'bg-brand-400/10' },
    { label: 'Active Stock Units', value: stats.active_inventory_value,icon: Activity,      color: 'text-cyan-400',   bg: 'bg-cyan-400/10' },
    { label: 'Dead Stock',         value: stats.dead_stock_count,      icon: Archive,       color: 'text-orange-400', bg: 'bg-orange-400/10' },
    { label: 'Expiring Soon',      value: stats.expiring_soon_count,   icon: Clock,         color: 'text-yellow-400', bg: 'bg-yellow-400/10' },
    { label: 'Expired Products',   value: stats.expired_count,         icon: AlertTriangle, color: 'text-red-400',    bg: 'bg-red-400/10' },
    { label: 'Pending Verifications',value: stats.pending_verifications,icon: TrendingUp,  color: 'text-ink-muted',  bg: 'bg-surface-4' },
  ] : []

  const pieData = stats ? [
    { name: 'Verified',  value: stats.total_verified },
    { name: 'Pending',   value: stats.pending_verifications },
    { name: 'Expiring',  value: stats.expiring_soon_count },
    { name: 'Dead Stock',value: stats.dead_stock_count },
  ] : []

  const barData = reports.slice(0, 6).map(r => ({
    name: r.invoice_number?.slice(-6) || `#${r.invoice_id}`,
    Expected: r.total_expected,
    Detected: r.total_detected,
    Missing:  r.total_missing,
  }))

  if (loading) return <DashboardSkeleton />

  return (
    <div>
      {/* Header */}
      <div className="page-header flex items-center justify-between">
        <div>
          <h1 className="page-title">Dashboard</h1>
          <p className="page-subtitle">System overview — {format(new Date(), 'EEEE, d MMMM yyyy')}</p>
        </div>
        <button onClick={load} className="btn-secondary text-xs">
          <RefreshCw size={13} /> Refresh
        </button>
      </div>

      {/* Stat Grid */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
        {STAT_CARDS.map(({ label, value, icon: Icon, color, bg }) => (
          <div key={label} className="stat-card">
            <div className={`w-8 h-8 rounded-lg ${bg} flex items-center justify-center mb-2`}>
              <Icon size={15} className={color} />
            </div>
            <p className="stat-value">{value ?? '—'}</p>
            <p className="stat-label">{label}</p>
          </div>
        ))}
      </div>

      {/* Charts Row */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-6">
        {/* Bar Chart */}
        <div className="card md:col-span-2">
          <h3 className="font-display font-semibold text-sm text-ink mb-4">Recent Verification Reports</h3>
          {barData.length > 0 ? (
            <ResponsiveContainer width="100%" height={200}>
              <BarChart data={barData} barSize={14}>
                <XAxis dataKey="name" tick={{ fill: '#7d8590', fontSize: 11 }} />
                <YAxis tick={{ fill: '#7d8590', fontSize: 11 }} />
                <Tooltip
                  contentStyle={{ background: '#161b22', border: '1px solid #30363d', borderRadius: 8 }}
                  labelStyle={{ color: '#e6edf3' }}
                />
                <Bar dataKey="Expected" fill="#3b82f6" radius={[3,3,0,0]} />
                <Bar dataKey="Detected" fill="#25a266" radius={[3,3,0,0]} />
                <Bar dataKey="Missing"  fill="#ef4444" radius={[3,3,0,0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="h-48 flex items-center justify-center text-ink-muted text-sm">
              No reports yet
            </div>
          )}
        </div>

        {/* Pie Chart */}
        <div className="card">
          <h3 className="font-display font-semibold text-sm text-ink mb-4">Stock Overview</h3>
          <ResponsiveContainer width="100%" height={200}>
            <PieChart>
              <Pie data={pieData} cx="50%" cy="50%" innerRadius={50} outerRadius={75}
                   dataKey="value" paddingAngle={3}>
                {pieData.map((_, i) => (
                  <Cell key={i} fill={PIE_COLORS[i % PIE_COLORS.length]} />
                ))}
              </Pie>
              <Tooltip contentStyle={{ background: '#161b22', border: '1px solid #30363d', borderRadius: 8 }} />
              <Legend wrapperStyle={{ fontSize: 11, color: '#7d8590' }} />
            </PieChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Quick Actions */}
      <div className="card">
        <h3 className="font-display font-semibold text-sm text-ink mb-3">Quick Actions</h3>
        <div className="flex flex-wrap gap-2">
          <button onClick={() => navigate('/invoices')}    className="btn-secondary text-xs">New Invoice</button>
          <button onClick={() => navigate('/verification')} className="btn-secondary text-xs">Start Verification</button>
          <button onClick={() => navigate('/barcode')}     className="btn-secondary text-xs">Scan Barcode</button>
          <button onClick={async () => {
            await Promise.all([inventoryAPI.runExpiryCheck(), inventoryAPI.runDeadStock()])
            toast.success('Analysis complete')
            load()
          }} className="btn-secondary text-xs">Run Analysis</button>
        </div>
      </div>
    </div>
  )
}

function DashboardSkeleton() {
  return (
    <div>
      <div className="page-header"><div className="skeleton h-7 w-40 mb-2" /><div className="skeleton h-4 w-56" /></div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
        {Array(8).fill(0).map((_, i) => <div key={i} className="skeleton h-24 rounded-xl" />)}
      </div>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="skeleton h-64 rounded-xl md:col-span-2" />
        <div className="skeleton h-64 rounded-xl" />
      </div>
    </div>
  )
}
