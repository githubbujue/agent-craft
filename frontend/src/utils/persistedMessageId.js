// Only server-confirmed message ids may be used for feedback.
export function normalizePersistedMessageId(value) {
  if (typeof value === 'number') {
    return Number.isSafeInteger(value) && value > 0 ? String(value) : null;
  }
  if (typeof value !== 'string' || !/^[1-9][0-9]{0,18}$/.test(value)) return null;
  if (value.length === 19 && value > '9223372036854775807') return null;
  return value;
}

export function idFromHistory(message) {
  return normalizePersistedMessageId(message?.persistedMessageId ?? message?.id);
}

export function idFromSaved(event) {
  if (event?.type !== 'saved') return null;
  return normalizePersistedMessageId(event.persistedMessageId ?? event.messageId);
}

export function canSubmitFeedback(message) {
  return message?.role === 'assistant'
    && !message.isStreaming
    && !message.processingStep
    && normalizePersistedMessageId(message.persistedMessageId) !== null;
}
