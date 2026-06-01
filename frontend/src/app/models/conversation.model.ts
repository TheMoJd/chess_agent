// Mirror des Pydantic backend (cf. backend/app/models/conversation.py).
import { ToolCallTrace } from './chat.model';

/** Item de la sidebar : une conversation passée de l'utilisateur. */
export interface ConversationSummary {
  session_id: string;
  title: string;
  last_fen: string | null;
  updated_at: string; // ISO 8601 (Pydantic datetime sérialisé)
}

/** Un message reconstruit depuis l'historique LangGraph (user ou assistant). */
export interface HistoryMessage {
  role: 'user' | 'assistant';
  text: string;
  tool_calls: ToolCallTrace[];
}

/** Réponse de rehydratation : chat + dernière position de l'échiquier. */
export interface ConversationMessagesResponse {
  session_id: string;
  last_fen: string | null;
  messages: HistoryMessage[];
}
