import { fetchProtectedBlob, httpClient } from './httpClient'

// Prescription Intelligence service.
export const prescriptionService = {
  async listPrescriptions() {
    const { data } = await httpClient.get('/prescriptions')
    return data
  },

  async getPrescription(prescriptionId) {
    const { data } = await httpClient.get(`/prescriptions/${prescriptionId}`)
    return data
  },

  async uploadPrescription(file, { familyProfileId = null, asyncOcr = true, onUploadProgress } = {}) {
    const formData = new FormData()
    formData.append('file', file)
    formData.append('async_ocr', asyncOcr ? 'true' : 'false')
    if (familyProfileId) formData.append('family_profile_id', familyProfileId)
    const { data } = await httpClient.post('/prescriptions/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 180000,
      onUploadProgress: event => {
        if (onUploadProgress && event.total) {
          onUploadProgress(Math.round((event.loaded * 100) / event.total))
        }
      },
    })
    return data
  },

  async rerunOcr(prescriptionId, { asyncOcr = true } = {}) {
    const { data } = await httpClient.post(
      `/prescriptions/${prescriptionId}/process`,
      undefined,
      { params: { async_ocr: asyncOcr }, timeout: 180000 }
    )
    return data
  },

  async reviewPrescription(prescriptionId, payload) {
    const { data } = await httpClient.put(`/prescriptions/${prescriptionId}/review`, payload)
    return data
  },

  async confirmPrescription(
    prescriptionId,
    {
      add_to_medicines = true,
      acknowledged_safety_disclaimer = false,
      auto_create_reminders = true,
      timezone = undefined,
      start_date = undefined,
    }
  ) {
    const body = {
      add_to_medicines,
      acknowledged_safety_disclaimer,
      auto_create_reminders,
    }
    if (timezone) body.timezone = timezone
    if (start_date) body.start_date = start_date
    const { data } = await httpClient.post(`/prescriptions/${prescriptionId}/confirm`, body)
    return data
  },

  async getReminderProposals(prescriptionId) {
    const { data } = await httpClient.get(`/prescriptions/${prescriptionId}/reminder-proposals`)
    return data
  },

  async createRemindersFromPrescription(prescriptionId, payload) {
    const { data } = await httpClient.post(`/prescriptions/${prescriptionId}/create-reminders`, payload)
    return data
  },

  async fetchDocumentBlob(prescriptionId) {
    return fetchProtectedBlob(`/prescriptions/${prescriptionId}/document`)
  },

  async deletePrescription(prescriptionId) {
    await httpClient.delete(`/prescriptions/${prescriptionId}`)
  },
}
