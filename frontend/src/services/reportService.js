import { httpClient } from './httpClient'

// FastAPI Adherence Report endpoints (/adherence).
export const reportService = {
  async getSummary(params = {}) {
    const cleanParams = Object.fromEntries(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
    )
    const { data } = await httpClient.get('/adherence/summary', { params: cleanParams })
    return data
  },

  async getWeekly(weeks = 4) {
    const { data } = await httpClient.get('/adherence/weekly', { params: { weeks } })
    return data
  },

  async getMedicineAdherence(medicineId, params = {}) {
    const cleanParams = Object.fromEntries(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
    )
    const { data } = await httpClient.get(`/adherence/medicine/${medicineId}`, {
      params: cleanParams,
    })
    return data
  },
}
