import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider, useAuth } from './contexts/AuthContext'
import { PageLoader } from './components/UI'
import Login from './pages/Login'
import Register from './pages/Register'
import Dashboard from './pages/Dashboard'
import Trips from './pages/Trips'
import TripCreate from './pages/TripCreate'
import TripDetail from './pages/TripDetail'
import Budget from './pages/Budget'
import Itinerary from './pages/Itinerary'
import Simulator from './pages/Simulator'
import MapSafety from './pages/MapSafety'
import Community from './pages/Community'
import Guardian from './pages/Guardian'
import GuardianShare from './pages/GuardianShare'
import TrustedContacts from './pages/TrustedContacts'
import SafeStay from './pages/SafeStay'
import SafeZone from './pages/SafeZone'
import DiscreetSOS from './pages/DiscreetSOS'
import SOSShare from './pages/SOSShare'

function ProtectedRoute({ children }) {
  const { user, loading } = useAuth()
  if (loading) return <PageLoader />
  return user ? children : <Navigate to="/login" replace />
}

function PublicRoute({ children }) {
  const { user, loading } = useAuth()
  if (loading) return <PageLoader />
  return user ? <Navigate to="/dashboard" replace /> : children
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login"    element={<PublicRoute><Login /></PublicRoute>} />
          <Route path="/register" element={<PublicRoute><Register /></PublicRoute>} />

          <Route path="/dashboard" element={<ProtectedRoute><Dashboard /></ProtectedRoute>} />
          <Route path="/trips"     element={<ProtectedRoute><Trips /></ProtectedRoute>} />
          <Route path="/trips/new" element={<ProtectedRoute><TripCreate /></ProtectedRoute>} />
          <Route path="/trips/:id" element={<ProtectedRoute><TripDetail /></ProtectedRoute>} />
          <Route path="/budget"    element={<ProtectedRoute><Budget /></ProtectedRoute>} />
          <Route path="/itinerary" element={<ProtectedRoute><Itinerary /></ProtectedRoute>} />
          <Route path="/simulator" element={<ProtectedRoute><Simulator /></ProtectedRoute>} />
          <Route path="/map"       element={<ProtectedRoute><MapSafety /></ProtectedRoute>} />
          <Route path="/community" element={<ProtectedRoute><Community /></ProtectedRoute>} />
          <Route path="/guardian"  element={<ProtectedRoute><Guardian /></ProtectedRoute>} />
          <Route path="/guardian/share/:token" element={<GuardianShare />} />
          <Route path="/contacts"  element={<ProtectedRoute><TrustedContacts /></ProtectedRoute>} />
          <Route path="/safestay"  element={<ProtectedRoute><SafeStay /></ProtectedRoute>} />
          <Route path="/safezone"  element={<ProtectedRoute><SafeZone /></ProtectedRoute>} />
          <Route path="/sos"       element={<ProtectedRoute><DiscreetSOS /></ProtectedRoute>} />
          <Route path="/sos/share/:token" element={<SOSShare />} />

          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  )
}
