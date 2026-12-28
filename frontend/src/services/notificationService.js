import { httpClient } from './httpClient'

// FastAPI In-App Notification endpoints (/notifications).
// Viewing or generating notifications never marks doses as Taken.
export const notificationService = {
  async listNotifications(unreadOnly = false) {
    const { data } = await httpClient.get('/notifications', {
      params: { unread_only: unreadOnly },
    })
    return data
  },

  async getUnreadCount() {
    const { data } = await httpClient.get('/notifications/unread-count')
    return data
  },

  async generateDue(lookbackHours = 24) {
    const { data } = await httpClient.post('/notifications/generate-due', null, {
      params: { lookback_hours: lookbackHours },
    })
    return data
  },

  async markAsRead(notificationId) {
    const { data } = await httpClient.patch(`/notifications/${notificationId}/read`)
    return data
  },
}
