import axios from 'axios'
import { configStatus, supabase } from '../lib/supabase'

// Centralized Axios client for the FastAPI backend (MongoDB Atlas + OCR + Groq + FAISS).
// Automatically attaches the authenticated Supabase access token as a Bearer JWT.
// Attempts a single token refresh on 401 before invoking the logout handler.
export const httpClient = axios.create({
  baseURL: configStatus.isApiConfigured ? configStatus.apiBaseUrl : undefined,
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json',
  },
})

let unauthorizedHandler = null
let refreshInFlight = null

export function registerUnauthorizedHandler(handler) {
  unauthorizedHandler = handler
}

function createNormalizedError(error) {
  if (axios.isCancel(error) || error.code === 'ERR_CANCELED') {
    return Object.assign(
      new Error('Request cancelled.'),
      { status: 0, code: 'CANCELED', isCanceled: true }
    )
  }

  if (!error.response) {
    if (error.code === 'ECONNABORTED') {
      return Object.assign(
        new Error('The request took too long to respond. Please retry or check your connection.'),
        { status: 0, code: 'TIMEOUT' }
      )
    }
    return Object.assign(
      new Error(
        configStatus.isApiConfigured
          ? 'Unable to connect to the MediTrack service right now. Please try again in a moment.'
          : 'Service configuration is incomplete. Please contact support.'
      ),
      { status: 0, code: 'NETWORK_ERROR' }
    )
  }

  const { status, data } = error.response
  let message = 'An unexpected server error occurred.'

  if (typeof data?.detail === 'string') {
    message = data.detail
  } else if (Array.isArray(data?.detail) && data.detail.length > 0) {
    message = data.detail
      .map(item => {
        const field = Array.isArray(item.loc) ? item.loc.slice(1).join('.') : ''
        return field ? `${field}: ${item.msg}` : item.msg
      })
      .join(' • ')
  } else if (typeof data?.message === 'string') {
    message = data.message
  } else if (status === 401) {
    message = 'Your session has expired or is unauthorized. Please log in again.'
  } else if (status === 403) {
    message = 'You do not have permission to perform this action.'
  } else if (status === 404) {
    message = 'The requested record or endpoint was not found.'
  } else if (status === 409) {
    message = 'A conflicting record already exists.'
  } else if (status === 429) {
    message = 'Rate limit reached. Please wait a moment and try again.'
  } else if (status >= 500) {
    message = 'The backend service encountered an error. Please try again shortly.'
  }

  return Object.assign(new Error(message), { status, data })
}

async function tryRefreshAccessToken() {
  if (!supabase) return null
  if (!refreshInFlight) {
    refreshInFlight = supabase.auth
      .refreshSession()
      .then(({ data, error }) => {
        if (error || !data?.session?.access_token) return null
        return data.session.access_token
      })
      .catch(() => null)
      .finally(() => {
        refreshInFlight = null
      })
  }
  return refreshInFlight
}

httpClient.interceptors.request.use(async config => {
  if (!configStatus.isApiConfigured) {
    return Promise.reject(
      Object.assign(
        new Error('FastAPI backend URL is missing. Set VITE_API_BASE_URL in frontend/.env.local.'),
        { status: 0, code: 'API_UNCONFIGURED' }
      )
    )
  }

  // Only inject current Supabase session token if caller hasn't already provided a refreshed one
  if (supabase && !config._skipAuthRefresh && !config.headers?.Authorization) {
    const { data } = await supabase.auth.getSession()
    const token = data?.session?.access_token
    if (token) {
      config.headers = config.headers || {}
      config.headers.Authorization = `Bearer ${token}`
    }
  }

  return config
})

httpClient.interceptors.response.use(
  response => response,
  async error => {
    const originalRequest = error.config
    const status = error.response?.status

    if (
      status === 401 &&
      supabase &&
      originalRequest &&
      !originalRequest._retried &&
      !originalRequest._skipAuthRefresh
    ) {
      originalRequest._retried = true
      const freshToken = await tryRefreshAccessToken()
      if (freshToken) {
        originalRequest.headers = originalRequest.headers || {}
        originalRequest.headers.Authorization = `Bearer ${freshToken}`
        return httpClient(originalRequest)
      }
      if (typeof unauthorizedHandler === 'function') {
        unauthorizedHandler(createNormalizedError(error))
      }
    }

    return Promise.reject(createNormalizedError(error))
  }
)

export async function fetchProtectedBlob(path) {
  const response = await httpClient.get(path, { responseType: 'blob' })
  return {
    blob: response.data,
    contentType: response.headers?.['content-type'] || response.data?.type || 'application/octet-stream',
  }
}
