import { httpClient } from './httpClient'

// Educational AI Medicine Assistant & History service.
// ChatRequest accepts `{ question, conversation_id? }`.
export const assistantService = {
  async sendMessage({ question, conversationId = null, language = 'en', signal } = {}) {
    const payload = { question, language }
    if (conversationId) payload.conversation_id = conversationId
    const { data } = await httpClient.post('/assistant/chat', payload, {
      timeout: 60000,
      signal,
    })
    return data
  },

  async listConversations({ signal } = {}) {
    const { data } = await httpClient.get('/assistant/history', { signal })
    return data
  },

  async getConversation(conversationId, { signal } = {}) {
    const { data } = await httpClient.get(`/assistant/history/${conversationId}`, { signal })
    return data
  },

  async deleteConversation(conversationId) {
    await httpClient.delete(`/assistant/history/${conversationId}`)
  },

  async submitFeedback({ conversationId, rating, helpful, comment = '' }) {
    const payload = {
      conversation_id: conversationId,
      rating,
      helpful,
    }
    if (comment && comment.trim()) payload.comment = comment.trim()
    const { data } = await httpClient.post('/assistant/feedback', payload)
    return data
  },

  async listKnowledgeDocuments({ signal } = {}) {
    const { data } = await httpClient.get('/assistant/knowledge/documents', { signal })
    return data
  },
}
