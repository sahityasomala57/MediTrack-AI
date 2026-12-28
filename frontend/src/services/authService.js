import { httpClient } from './httpClient'

// FastAPI user identity, profile, and family profile endpoints (keyed by Supabase UUID `sub`).
export const authService = {
  async getCurrentUser() {
    const { data } = await httpClient.get('/auth/me')
    return data
  },

  async getProfile() {
    const { data } = await httpClient.get('/users/profile')
    return data
  },

  async updateProfile({ full_name, phone_number, preferred_timezone, reminder_times }) {
    const payload = {}
    if (full_name !== undefined) payload.full_name = full_name
    if (phone_number !== undefined) payload.phone_number = phone_number || null
    if (preferred_timezone !== undefined) payload.preferred_timezone = preferred_timezone
    if (reminder_times !== undefined) payload.reminder_times = reminder_times
    const { data } = await httpClient.put('/users/profile', payload)
    return data
  },

  async listFamilyProfiles() {
    const { data } = await httpClient.get('/family-profiles')
    return data
  },

  async createFamilyProfile(payload) {
    const { data } = await httpClient.post('/family-profiles', payload)
    return data
  },

  async updateFamilyProfile(profileId, payload) {
    const { data } = await httpClient.put(`/family-profiles/${profileId}`, payload)
    return data
  },

  async deleteFamilyProfile(profileId) {
    await httpClient.delete(`/family-profiles/${profileId}`)
  },
}
