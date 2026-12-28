import { Routes, Route, Navigate } from 'react-router-dom'
import { AuthProvider } from './context/AuthContext'
import { AppDataProvider } from './context/AppDataContext'
import { ToastProvider } from './context/ToastContext'
import { ThemeProvider } from './context/ThemeContext'
import { I18nProvider } from './i18n/I18nContext'
import { ProtectedRoute } from './components/ProtectedRoute'
import AppLayout from './layouts/AppLayout'
import Auth from './pages/Auth'
import ForgotPassword from './pages/ForgotPassword'
import ResetPassword from './pages/ResetPassword'
import VerifyEmail from './pages/VerifyEmail'
import AuthCallback from './pages/AuthCallback'
import Dashboard from './pages/Dashboard'
import Upload from './pages/Upload'
import Medicines from './pages/Medicines'
import Reminders from './pages/Reminders'
import Assistant from './pages/Assistant'
import Reports from './pages/Reports'
import Settings from './pages/Settings'
import MedicineLookup from './pages/MedicineLookup'
import Appointments from './pages/Appointments'

export default function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <I18nProvider>
            <AppDataProvider>
            <Routes>
              {/* Public authentication routes */}
              <Route path="/login" element={<Auth key="login" />} />
              <Route path="/register" element={<Auth key="register" register />} />
              <Route path="/forgot-password" element={<ForgotPassword />} />
              <Route path="/reset-password" element={<ResetPassword />} />
              <Route path="/verify-email" element={<VerifyEmail />} />
              <Route path="/auth/callback" element={<AuthCallback />} />

              {/* Protected application routes */}
              <Route
                element={
                  <ProtectedRoute>
                    <AppLayout />
                  </ProtectedRoute>
                }
              >
                <Route path="/" element={<Dashboard />} />
                <Route path="/upload" element={<Upload />} />
                <Route path="/medicines" element={<Medicines />} />
                <Route path="/reminders" element={<Reminders />} />
                <Route path="/assistant" element={<Assistant />} />
                <Route path="/medicine-info" element={<MedicineLookup />} />
                <Route path="/appointments" element={<Appointments />} />
                <Route path="/reports" element={<Reports />} />
                <Route path="/settings" element={<Settings />} />
              </Route>

              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
            </AppDataProvider>
          </I18nProvider>
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>
  )
}
