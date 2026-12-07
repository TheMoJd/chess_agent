import { describe, expect, it } from 'vitest';

import { FALLBACK_TOOL_META, TOOL_META, getToolMeta } from './tool-meta';

describe('getToolMeta', () => {
  it('returns the dedicated presentation of a known agent tool', () => {
    const meta = getToolMeta('stockfish_evaluate');

    expect(meta).toBe(TOOL_META['stockfish_evaluate']);
    expect(meta.label).toBe('Évaluation Stockfish');
  });

  it('falls back to a neutral card for an unknown tool', () => {
    expect(getToolMeta('does_not_exist')).toBe(FALLBACK_TOOL_META);
  });

  it('declares literal Tailwind classes so production purge keeps them', () => {
    for (const meta of [...Object.values(TOOL_META), FALLBACK_TOOL_META]) {
      expect(meta.bgClass).toMatch(/^bg-[a-z]+-\d{2,3}$/);
      expect(meta.textClass).toMatch(/^text-[a-z]+-\d{2,3}$/);
    }
  });
});
