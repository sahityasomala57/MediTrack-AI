import { httpClient } from './httpClient'

// FastAPI Medication Reminder endpoints (actual routes without /api/v1 prefix).
export const reminderService = {
  async listReminders(params = {}) {
    const cleanParams = Object.fromEntries(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
    )
    const { data } = await httpClient.get('/reminders', { params: cleanParams })
    return data
  },

  async getTodayReminders(timezone = 'UTC') {
    const { data } = await httpClient.get('/reminders/today', { params: { timezone } })
    return data
  },

  async getUpcomingReminders(days = 7, timezone = 'UTC') {
    const { data } = await httpClient.get('/reminders/upcoming', { params: { days, timezone } })
    return data
  },

  async getReminder(reminderId) {
    const { data } = await httpClient.get(`/reminders/${reminderId}`)
    return data
  },

  async createReminder(payload) {
    // Matches ReminderCreateRequest (extra="forbid")
    const { data } = await httpClient.post('/reminders', payload)
    return data
  },

  async updateReminder(reminderId, payload) {
    // Matches ReminderUpdateRequest (PUT, extra="forbid")
    const { data } = await httpClient.put(`/reminders/${reminderId}`, payload)
    return data
  },

  async updateStatus(reminderId, isActive) {
    const { data } = await httpClient.patch(`/reminders/${reminderId}/status`, {
      is_active: Boolean(isActive),
    })
    return data
  },

  async deleteReminder(reminderId) {
    await httpClient.delete(`/reminders/${reminderId}`)
  },
}
