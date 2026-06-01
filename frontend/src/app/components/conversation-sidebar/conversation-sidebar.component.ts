import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  computed,
  inject,
} from '@angular/core';
import { LucideAngularModule, MessageSquare, Plus } from 'lucide-angular';

import { ConversationSummary } from '../../models/conversation.model';
import { Message } from '../../models/message.model';
import { ChatService } from '../../services/chat.service';
import { ChessService } from '../../services/chess.service';
import { ConversationService } from '../../services/conversation.service';
import { SessionService } from '../../services/session.service';

/**
 * Sidebar gauche type ChatGPT/Claude : liste des conversations + bouton
 * "Nouvelle conversation".
 *
 * Orchestre la bascule entre conversations en coordonnant 4 services :
 * - session : adopte le session_id de la conversation (thread LangGraph),
 * - conversation : récupère l'historique reconstruit,
 * - chat : remplace les messages affichés,
 * - chess : replace l'échiquier sur la dernière position connue.
 *
 * Desktop-only (POC) : masquée en < lg.
 */
@Component({
  selector: 'app-conversation-sidebar',
  standalone: true,
  imports: [LucideAngularModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="flex flex-col h-full bg-slate-50 border-r border-slate-200">
      <div class="p-3">
        <button
          type="button"
          class="w-full px-3 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white
                 text-sm font-medium flex items-center justify-center gap-2 transition
                 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:ring-offset-2"
          (click)="newConversation()"
        >
          <lucide-icon [img]="plusIcon" class="w-4 h-4"></lucide-icon>
          Nouvelle conversation
        </button>
      </div>

      <div class="flex-1 overflow-y-auto px-2 pb-2 space-y-1 min-h-0">
        @for (c of conversations(); track c.session_id) {
          <button
            type="button"
            class="w-full text-left px-3 py-2 rounded-lg flex items-center gap-2
                   text-sm transition focus:outline-none focus:ring-2 focus:ring-blue-500"
            [class]="
              c.session_id === activeId()
                ? 'bg-blue-100 text-blue-900 font-medium'
                : 'text-slate-700 hover:bg-slate-100'
            "
            (click)="openConversation(c)"
          >
            <lucide-icon
              [img]="chatIcon"
              class="w-4 h-4 shrink-0 text-slate-400"
            ></lucide-icon>
            <span class="truncate">{{ c.title }}</span>
          </button>
        } @empty {
          <p class="px-3 py-6 text-xs text-slate-400 text-center">
            Aucune conversation pour l'instant. Joue un coup ou pose une question
            pour démarrer.
          </p>
        }
      </div>
    </div>
  `,
})
export class ConversationSidebarComponent implements OnInit {
  private readonly conv = inject(ConversationService);
  private readonly session = inject(SessionService);
  private readonly chat = inject(ChatService);
  private readonly chess = inject(ChessService);

  protected readonly plusIcon = Plus;
  protected readonly chatIcon = MessageSquare;

  protected readonly conversations = this.conv.conversations;
  protected readonly activeId = computed(() => this.session.sessionId());

  ngOnInit(): void {
    // Charge la liste au montage. error noop : si 401, l'intercepteur logout.
    this.conv.list().subscribe({ error: () => {} });
  }

  /** Démarre un thread vierge : nouveau session_id, chat et board réinitialisés. */
  newConversation(): void {
    this.session.reset();
    this.chat.clear();
    this.chess.reset();
  }

  /** Rouvre une conversation : adopte son thread, recharge chat + position. */
  openConversation(c: ConversationSummary): void {
    if (c.session_id === this.session.sessionId()) return;
    this.conv.getMessages(c.session_id).subscribe({
      next: (res) => {
        this.session.setSessionId(c.session_id);
        const messages: Message[] = res.messages.map((m) => ({
          id: crypto.randomUUID(),
          role: m.role,
          text: m.text,
          toolCalls: m.tool_calls,
          timestamp: Date.now(),
        }));
        this.chat.loadHistory(messages);
        this.chess.loadPosition(res.last_fen);
      },
      error: () => {},
    });
  }
}
