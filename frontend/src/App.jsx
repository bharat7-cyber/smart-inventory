import { Routes, Route, Navigate } from 'react-router-dom'
import { useAuth } from './store/AuthContext'
import Layout from './components/common/Layout'
import LoginPage from './pages/LoginPage'
import DashboardPage from './pages/DashboardPage'
import InvoicePage from './pages/InvoicePage'
import VerificationPage from './pages/VerificationPage'
import BarcodePage from './pages/BarcodePage'
import ExpiryPage from './pages/ExpiryPage'
import DeadStockPage from './pages/DeadStockPage'
import ReportsPage from './pages/ReportsPage'
import ProductsPage from './pages/ProductsPage'
import CopilotPage from './pages/CopilotPage'
import BarcodeVerificationPage from './pages/BarcodeVerificationPage'
import FestivalDashboard from './pages/FestivalDashboard' // 🚀 Corrected Default Import

function PrivateRoute({ children }) {
  const { user, loading } = useAuth()
  if (loading) return (
    <div className="min-h-screen flex items-center justify-center">
      <div className="w-8 h-8 border-2 border-brand-600 border-t-transparent rounded-full animate-spin" />
    </div>
  )
  return user ? children : <Navigate to="/login" replace />
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      
      {/* Protected Layout Routes */}
      <Route path="/" element={<PrivateRoute><Layout /></PrivateRoute>}>
        <Route index element={<Navigate to="/dashboard" replace />} />
        <Route path="dashboard"   element={<DashboardPage />} />
        <Route path="invoices"    element={<InvoicePage />} />
        <Route path="verification/:invoiceId" element={<VerificationPage />} />
        <Route path="verification" element={<VerificationPage />} />
        <Route path="barcode"     element={<BarcodePage />} />
        <Route path="expiry"      element={<ExpiryPage />} />
        <Route path="dead-stock"  element={<DeadStockPage />} />
        <Route path="products"    element={<ProductsPage />} />
        <Route path="reports"     element={<ReportsPage />} />
        <Route path="copilot"     element={<CopilotPage />} />
        <Route path="barcode-verification"  element={<BarcodeVerificationPage />} />
        <Route path="festival"    element={<FestivalDashboard />} /> {/* 🚀 Added Registered Route */}
      </Route>

      {/* Wildcard Fallback */}
      <Route path="*" element={<Navigate to="/dashboard" replace />} />
    </Routes>
  )
}