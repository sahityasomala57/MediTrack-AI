import { httpClient } from './httpClient'

// FastAPI Medication Log & Missed-Dose endpoints (/medication-logs).
export const medicationLogService = {
  async createLog(payload) {
    // Matches MedicationLogCreateRequest (extra="forbid")
    const { data } = await httpClient.post('/medication-logs', payload)
    return data
  },

  async listLogs(params = {}) {
    const cleanParams = Object.fromEntries(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
    )
    const { data } = await httpClient.get('/medication-logs', { params: cleanParams })
    return data
  },

  async getMissedDoses(params = { lookback_days: 7 }) {
    const { data } = await httpClient.get('/medication-logs/missed', { params })
    return data
  },

  async getLog(logId) {
    const { data } = await httpClient.get(`/medication-logs/${logId}`)
    return data
  },

  async updateLog(logId, payload) {
    // Matches MedicationLogUpdateRequest (PUT, extra="forbid")
    const { data } = await httpClient.put(`/medication-logs/${logId}`, payload)
    return data
  },
}
