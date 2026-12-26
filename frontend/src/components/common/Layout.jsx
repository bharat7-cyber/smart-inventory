import { Outlet, NavLink, useNavigate } from 'react-router-dom'
import { useAuth } from '../../store/AuthContext'
import {
  LayoutDashboard, FileText, Camera, QrCode,
  AlertTriangle, Archive, BarChart2, Package,
  LogOut, Cpu, ChevronRight, Bot, Sparkles // 👈 Added Sparkles here
} from 'lucide-react'

const NAV = [
  { to: '/dashboard',            icon: LayoutDashboard, label: 'Dashboard' },
  { to: '/invoices',             icon: FileText,        label: 'Invoices' },
  { to: '/verification',         icon: Camera,          label: 'Live Verification' },
  { to: '/barcode',              icon: QrCode,          label: 'Barcode Scanner' },
  { to: '/expiry',               icon: AlertTriangle,   label: 'Expiry Tracking' },
  { to: '/dead-stock',           icon: Archive,         label: 'Dead Stock' },
  { to: '/products',             icon: Package,         label: 'Products' },
  { to: '/reports',              icon: BarChart2,       label: 'Reports' },
  { to: '/barcode-verification', icon: QrCode,          label: 'Barcode Verification' },
  { to: '/festival',             icon: Sparkles,        label: 'Festival Tracking' }, // 👈 Added Festival Tracking link here
]

const NAV_BOTTOM = [
  { to: '/copilot', icon: Bot, label: 'AI Copilot' },
]

export default function Layout() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()

  const handleLogout = () => { logout(); navigate('/login') }

  return (
    <div className="flex h-screen overflow-hidden bg-surface">
      {/* ── Sidebar ── */}
      <aside className="w-60 flex-shrink-0 bg-surface-2 border-r border-surface-4 flex flex-col">
        {/* Logo */}
        <div className="px-4 py-5 border-b border-surface-4">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 bg-brand-600 rounded-lg flex items-center justify-center shadow-glow-sm">
              <Cpu size={16} className="text-white" />
            </div>
            <div>
              <p className="font-display font-bold text-sm text-ink leading-none">SmartInventory</p>
              <p className="text-xs text-ink-muted mt-0.5">IoT Vision System</p>
            </div>
          </div>
        </div>

        {/* Nav */}
        <nav className="flex-1 px-3 py-4 space-y-0.5 overflow-y-auto">
          {NAV.map(({ to, icon: Icon, label }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                `sidebar-link ${isActive ? 'active' : ''}`
              }
            >
              <Icon size={16} />
              <span className="flex-1">{label}</span>
              <ChevronRight size={12} className="opacity-0 group-hover:opacity-50" />
            </NavLink>
          ))}

          {/* Divider before AI Copilot */}
          <div className="my-2 border-t border-surface-4" />

          {NAV_BOTTOM.map(({ to, icon: Icon, label }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                `sidebar-link ${isActive ? 'active' : ''}`
              }
            >
              <Icon size={16} />
              <span className="flex-1">{label}</span>
              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-brand-600/20 text-brand-400 leading-none">
                AI
              </span>
            </NavLink>
          ))}
        </nav>

        {/* User */}
        <div className="px-3 pb-4 border-t border-surface-4 pt-3">
          <div className="flex items-center gap-2.5 px-3 py-2 rounded-lg bg-surface-3">
            <div className="w-7 h-7 rounded-full bg-brand-600/30 border border-brand-600/50 flex items-center justify-center">
              <span className="text-xs font-bold text-brand-400">
                {user?.username?.[0]?.toUpperCase()}
              </span>
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-xs font-medium text-ink truncate">{user?.username}</p>
              <p className="text-xs text-ink-muted capitalize">{user?.role}</p>
            </div>
            <button
              onClick={handleLogout}
              className="text-ink-muted hover:text-red-400 transition-colors"
              title="Logout"
            >
              <LogOut size={14} />
            </button>
          </div>
        </div>
      </aside>

      {/* ── Main ── */}
      <main className="flex-1 overflow-y-auto">
        <div className="p-6 max-w-7xl mx-auto">
          <Outlet />
        </div>
      </main>
    </div>
  )
}