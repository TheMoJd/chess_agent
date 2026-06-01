import { HttpClient } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { Observable, tap } from 'rxjs';

import { environment } from '../../environments/environment';
import {
  ConversationMessagesResponse,
  ConversationSummary,
} from '../models/conversation.model';

/**
 * Liste et rehydratation des conversations de l'utilisateur (sidebar).
 *
 * La liste (`conversations` signal) alimente la sidebar. Le contenu d'une
 * conversation est récupéré à la demande via getMessages() au moment du switch.
 * L'auth (JWT) est ajoutée par l'auth.interceptor, rien à gérer ici.
 */
@Injectable({ providedIn: 'root' })
export class ConversationService {
  private readonly http = inject(HttpClient);
  private readonly base = `${environment.apiBaseUrl}/conversations`;

  readonly conversations = signal<ConversationSummary[]>([]);

  /** Recharge la liste des conversations (triée plus récente en premier côté backend). */
  list(): Observable<ConversationSummary[]> {
    return this.http
      .get<ConversationSummary[]>(this.base)
      .pipe(tap((items) => this.conversations.set(items)));
  }

  /** Récupère les messages reconstruits + dernière position d'une conversation. */
  getMessages(sessionId: string): Observable<ConversationMessagesResponse> {
    return this.http.get<ConversationMessagesResponse>(
      `${this.base}/${sessionId}/messages`,
    );
  }
}
