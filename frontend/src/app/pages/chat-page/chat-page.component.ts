import { ChangeDetectionStrategy, Component, OnInit, inject } from '@angular/core';

import { BoardComponent } from '../../components/board/board.component';
import { BoardControlsComponent } from '../../components/board-controls/board-controls.component';
import { ChatPanelComponent } from '../../components/chat-panel/chat-panel.component';
import { ConversationSidebarComponent } from '../../components/conversation-sidebar/conversation-sidebar.component';
import { HeaderComponent } from '../../components/header/header.component';
import { AuthService } from '../../services/auth.service';
import { ChatService } from '../../services/chat.service';
import { ChessService } from '../../services/chess.service';
import { ConversationService } from '../../services/conversation.service';
import { SessionService } from '../../services/session.service';

/**
 * Page principale : layout chess.com-like (board à gauche, chat à droite).
 *
 * Anciennement directement dans App, déplacée ici pour libérer App qui ne fait
 * plus que `<router-outlet>`. La structure interne (header + section + aside)
 * reste identique pour ne pas casser le rendu existant.
 *
 * Au ngOnInit, on appelle refreshMe() pour synchroniser le compteur de quota
 * avec le serveur : le user public en localStorage peut être périmé (ex : un
 * autre onglet a consommé entre-temps).
 */
@Component({
  selector: 'app-chat-page',
  standalone: true,
  imports: [
    BoardComponent,
    BoardControlsComponent,
    ChatPanelComponent,
    ConversationSidebarComponent,
    HeaderComponent,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="h-dvh w-screen flex flex-col overflow-hidden">
      <app-header></app-header>
      <main
        class="flex-1 grid grid-cols-1 lg:grid-cols-[260px_minmax(0,1fr)_440px] overflow-hidden"
      >
        <!-- Sidebar historique : desktop-only (POC). -->
        <app-conversation-sidebar
          class="hidden lg:flex min-h-0"
        ></app-conversation-sidebar>

        <section
          class="flex flex-col items-center justify-start gap-4 min-h-0 overflow-y-auto py-2 px-4"
        >
          <app-board class="w-full max-w-[640px]"></app-board>
          <app-board-controls></app-board-controls>
        </section>

        <aside
          class="bg-white border-l border-slate-200 flex flex-col overflow-hidden min-h-0"
        >
          <app-chat-panel class="flex-1 min-h-0"></app-chat-panel>
        </aside>
      </main>
    </div>
  `,
})
export class ChatPageComponent implements OnInit {
  private readonly auth = inject(AuthService);
  private readonly conv = inject(ConversationService);
  private readonly session = inject(SessionService);
  private readonly chat = inject(ChatService);
  private readonly chess = inject(ChessService);

  ngOnInit(): void {
    // Synchro initiale du quota : si le user vient d'un refresh navigateur
    // ou d'un autre onglet, le messages_used en localStorage peut être obsolète.
    // Le subscribe est noop : on s'appuie sur le tap interne qui met à jour
    // currentUser signal. Pas d'unsubscribe nécessaire (HttpClient complete).
    this.auth.refreshMe().subscribe({
      // Silencieux : si /me échoue (401), l'intercepteur logout déjà.
      error: () => {},
    });

    // Rehydrate la conversation courante (le session_id persiste en localStorage)
    // pour survivre à un refresh navigateur. 404 = thread jamais démarré → on
    // ignore et on reste sur une conversation vierge.
    this.conv.getMessages(this.session.sessionId()).subscribe({
      next: (res) => {
        if (res.messages.length === 0) return;
        this.chat.loadHistory(
          res.messages.map((m) => ({
            id: crypto.randomUUID(),
            role: m.role,
            text: m.text,
            toolCalls: m.tool_calls,
            timestamp: Date.now(),
          })),
        );
        this.chess.loadPosition(res.last_fen);
      },
      error: () => {},
    });
  }
}
