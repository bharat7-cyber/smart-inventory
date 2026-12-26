import { useState, useEffect } from 'react'
import { detectionAPI } from '../services/api'
import toast from 'react-hot-toast'
import { BarChart2, CheckCircle, AlertCircle, XCircle } from 'lucide-react'
import { format } from 'date-fns'

const STATUS_CONFIG = {
  verified: { badge: 'badge-green',  icon: CheckCircle,  label: 'Verified' },
  partial:  { badge: 'badge-yellow', icon: AlertCircle,  label: 'Partial' },
  failed:   { badge: 'badge-red',    icon: XCircle,      label: 'Failed' },
  extra:    { badge: 'badge-blue',   icon: CheckCircle,  label: 'Extra' },
}

export default function ReportsPage() {
  const [reports, setReports] = useState([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    detectionAPI.listReports({ limit: 100 })
      .then(({ data }) => setReports(data))
      .catch(() => toast.error('Failed to load reports'))
      .finally(() => setLoading(false))
  }, [])

  const totalExpected = reports.reduce((s, r) => s + r.total_expected, 0)
  const totalDetected = reports.reduce((s, r) => s + r.total_detected, 0)
  const totalMissing  = reports.reduce((s, r) => s + r.total_missing,  0)
  const verified      = reports.filter(r => r.status === 'verified').length

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Verification Reports</h1>
        <p className="page-subtitle">Historical delivery verification records</p>
      </div>

      {/* Summary */}
      <div className="grid grid-cols-4 gap-4 mb-6">
        <div className="stat-card">
          <BarChart2 size={15} className="text-ink-muted mb-1"/>
          <p className="stat-value">{reports.length}</p>
          <p className="stat-label">Total Reports</p>
        </div>
        <div className="stat-card">
          <CheckCircle size={15} className="text-brand-400 mb-1"/>
          <p className="stat-value text-brand-400">{verified}</p>
          <p className="stat-label">Fully Verified</p>
        </div>
        <div className="stat-card">
          <p className="stat-value">{totalDetected}</p>
          <p className="stat-label">Total Units Detected</p>
          <p className="stat-sub">of {totalExpected} expected</p>
        </div>
        <div className="stat-card">
          <p className="stat-value text-red-400">{totalMissing}</p>
          <p className="stat-label">Total Missing Units</p>
        </div>
      </div>

      {/* Table */}
      <div className="table-container">
        <table>
          <thead>
            <tr>
              <th>Invoice</th>
              <th>Expected</th>
              <th>Detected</th>
              <th>Missing</th>
              <th>Extra</th>
              <th>Accuracy</th>
              <th>Status</th>
              <th>Generated</th>
            </tr>
          </thead>
          <tbody>
            {loading
              ? Array(5).fill(0).map((_,i) => <tr key={i}><td colSpan={8}><div className="skeleton h-4 w-full"/></td></tr>)
              : reports.length === 0
                ? <tr><td colSpan={8} className="text-center text-ink-muted py-8">No reports yet</td></tr>
                : reports.map(r => {
                    const acc = r.total_expected > 0
                      ? Math.round((r.total_detected / r.total_expected) * 100)
                      : 0
                    const cfg = STATUS_CONFIG[r.status] || { badge: 'badge-gray', label: r.status }
                    return (
                      <tr key={r.id}>
                        <td className="font-mono text-xs text-brand-400">{r.invoice_number || `#${r.invoice_id}`}</td>
                        <td>{r.total_expected}</td>
                        <td className="text-brand-400">{r.total_detected}</td>
                        <td className={r.total_missing > 0 ? 'text-red-400 font-medium' : ''}>{r.total_missing}</td>
                        <td className={r.total_extra > 0 ? 'text-blue-400' : ''}>{r.total_extra}</td>
                        <td>
                          <div className="flex items-center gap-2">
                            <div className="w-16 h-1.5 bg-surface-4 rounded-full overflow-hidden">
                              <div
                                className="h-full rounded-full"
                                style={{ width: `${acc}%`, background: acc>=100?'#25a266':acc>=80?'#f59e0b':'#ef4444' }}
                              />
                            </div>
                            <span className="text-xs font-mono">{acc}%</span>
                          </div>
                        </td>
                        <td><span className={cfg.badge}>{cfg.label}</span></td>
                        <td className="text-xs text-ink-muted">{format(new Date(r.generated_at), 'dd MMM yy HH:mm')}</td>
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
