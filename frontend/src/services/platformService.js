import { fetchProtectedBlob, httpClient } from './httpClient'

// Authoritative medicine info (openFDA / DailyMed) & official label interaction lookup
export const medicineInfoService = {
  async search(query, limit = 6) {
    const { data } = await httpClient.get('/medicine-info/search', {
      params: { q: query, limit },
    })
    return data
  },

  async checkInteractions(medicines) {
    const { data } = await httpClient.post('/interactions/check', { medicines })
    return data
  },
}

// Doctor appointments CRUD (/appointments)
export const appointmentService = {
  async list(params = {}) {
    const clean = Object.fromEntries(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
    )
    const { data } = await httpClient.get('/appointments', { params: clean })
    return data
  },

  async create(payload) {
    const { data } = await httpClient.post('/appointments', payload)
    return data
  },

  async update(id, payload) {
    const { data } = await httpClient.put(`/appointments/${id}`, payload)
    return data
  },

  async remove(id) {
    await httpClient.delete(`/appointments/${id}`)
  },
}

// Medicine packaging / label recognition (/labels)
export const labelService = {
  async scan(file) {
    const form = new FormData()
    form.append('file', file)
    const { data } = await httpClient.post('/labels/scan', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000,
    })
    return data
  },

  async list() {
    const { data } = await httpClient.get('/labels')
    return data
  },

  async remove(id) {
    await httpClient.delete(`/labels/${id}`)
  },
}

// Family profiles CRUD (/family-profiles)
export const familyProfileService = {
  async list() {
    const { data } = await httpClient.get('/family-profiles')
    return data
  },

  async create(payload) {
    const { data } = await httpClient.post('/family-profiles', payload)
    return data
  },

  async update(id, payload) {
    const { data } = await httpClient.put(`/family-profiles/${id}`, payload)
    return data
  },

  async remove(id) {
    await httpClient.delete(`/family-profiles/${id}`)
  },
}

// Web Push subscription management
export const pushService = {
  async getConfig() {
    const { data } = await httpClient.get('/notifications/push/config')
    return data
  },

  async listSubscriptions() {
    const { data } = await httpClient.get('/notifications/push/subscriptions')
    return data
  },

  async subscribe(subscriptionJson) {
    const { data } = await httpClient.post('/notifications/push/subscribe', {
      endpoint: subscriptionJson.endpoint,
      keys: subscriptionJson.keys,
      user_agent: navigator.userAgent,
    })
    return data
  },

  async unsubscribe(endpoint) {
    await httpClient.post('/notifications/push/unsubscribe', { endpoint })
  },
}

// Account data export & permanent data deletion
export const accountService = {
  async exportData() {
    const { data } = await httpClient.get('/users/export')
    return data
  },

  async deleteAccount() {
    const { data } = await httpClient.delete('/users/account', {
      params: { confirm: 'DELETE' },
    })
    return data
  },

  async downloadPdfReport(params = {}) {
    const qs = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
    ).toString()
    const path = qs ? `/adherence/report/pdf?${qs}` : '/adherence/report/pdf'
    return fetchProtectedBlob(path)
  },
}
