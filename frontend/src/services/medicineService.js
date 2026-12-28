import { httpClient } from './httpClient'

// FastAPI Medicine Management endpoints (actual routes without /api/v1 prefix).
export const medicineService = {
  async listMedicines(params = {}) {
    const cleanParams = Object.fromEntries(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
    )
    const { data } = await httpClient.get('/medicines', { params: cleanParams })
    return data
  },

  async getMedicine(medicineId) {
    const { data } = await httpClient.get(`/medicines/${medicineId}`)
    return data
  },

  async createMedicine(payload) {
    // Matches MedicineCreateRequest (extra="forbid")
    const { data } = await httpClient.post('/medicines', payload)
    return data
  },

  async updateMedicine(medicineId, payload) {
    // Matches MedicineUpdateRequest (PUT, extra="forbid")
    const { data } = await httpClient.put(`/medicines/${medicineId}`, payload)
    return data
  },

  async updateStock(medicineId, payload) {
    const { data } = await httpClient.patch(`/medicines/${medicineId}/stock`, payload)
    return data
  },

  async updateStatus(medicineId, status) {
    // Allowed statuses: 'Active' | 'Completed' | 'Discontinued'
    const { data } = await httpClient.patch(`/medicines/${medicineId}/status`, { status })
    return data
  },

  async deleteMedicine(medicineId) {
    await httpClient.delete(`/medicines/${medicineId}`)
  },

  async listLowStock() {
    const { data } = await httpClient.get('/medicines/stock/low')
    return data
  },

  async listExpiring(days = 30) {
    const { data } = await httpClient.get('/medicines/expiring', { params: { days } })
    return data
  },
}
