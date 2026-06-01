import { computed, Injectable, signal } from '@angular/core';

export interface MoveRecord {
  san: string;
  fenAfter: string;
}

export type UserColor = 'white' | 'black';

const COLOR_STORAGE_KEY = 'chess_agent_user_color';

/** Position de départ standard. Exportée pour que board.component sache
 *  distinguer "reset au départ" (board.reset()) d'une restauration de FEN
 *  arbitraire (board.setFEN(fen)). */
export const INITIAL_FEN =
  'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';

/**
 * État du jeu côté front.
 *
 * On NE duplique PAS la logique d'échecs : ngx-chess-board valide les coups
 * en interne (via chess.js). On ne stocke que l'historique pour undo et la
 * FEN courante pour passer à l'agent.
 *
 * `userColor` représente la couleur que l'utilisateur a choisi d'apprendre.
 * Elle n'empêche pas de jouer les deux côtés sur l'échiquier (pas de bot dans
 * le MVP) — elle sert uniquement à orienter visuellement le board et à
 * formuler les messages envoyés à l'agent ("j'ai joué X" vs "les noirs jouent X").
 * Persistée en localStorage pour survivre aux refreshs et aux nouvelles parties.
 */
@Injectable({ providedIn: 'root' })
export class ChessService {
  /** Position "de base" courante : départ standard, OU une position restaurée
   *  depuis une conversation rouverte. La FEN effective = dernier coup joué
   *  par-dessus cette base. */
  readonly baseFen = signal<string>(INITIAL_FEN);

  readonly history = signal<MoveRecord[]>([]);
  readonly fen = computed(
    () => this.history().at(-1)?.fenAfter ?? this.baseFen(),
  );
  readonly canUndo = computed(() => this.history().length > 0);
  readonly moveCount = computed(() => this.history().length);

  readonly userColor = signal<UserColor>(this.loadUserColor());
  readonly isFlipped = computed(() => this.userColor() === 'black');

  recordMove(san: string, fenAfter: string): void {
    this.history.update((h) => [...h, { san, fenAfter }]);
  }

  undo(): void {
    this.history.update((h) => h.slice(0, -1));
  }

  reset(): void {
    this.history.set([]);
    this.baseFen.set(INITIAL_FEN);
  }

  /** Restaure l'échiquier sur une position donnée (conversation rouverte).
   *
   * On vide l'historique de coups et on pose `fen` comme base. Conséquence
   * assumée (POC) : `canUndo` est faux — l'utilisateur ne peut pas remonter
   * les coups d'avant la restauration (l'historique jouable n'est pas
   * reconstruit, seul le dernier FEN est connu). Il peut continuer à jouer
   * normalement à partir de cette position.
   */
  loadPosition(fen: string | null): void {
    this.history.set([]);
    this.baseFen.set(fen ?? INITIAL_FEN);
  }

  toggleUserColor(): UserColor {
    const next: UserColor = this.userColor() === 'white' ? 'black' : 'white';
    this.userColor.set(next);
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(COLOR_STORAGE_KEY, next);
    }
    return next;
  }

  private loadUserColor(): UserColor {
    if (typeof localStorage === 'undefined') return 'white';
    return localStorage.getItem(COLOR_STORAGE_KEY) === 'black'
      ? 'black'
      : 'white';
  }
}
