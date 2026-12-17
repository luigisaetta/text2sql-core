// A rough guess of the language of a question, from common words: only to write the
// drill-down questions of the charts in the language of the conversation.

export type Language = "en" | "it";

// short words frequent in questions about data; words common to both ("in") are left out
const ITALIAN = new Set([
  "il", "lo", "la", "gli", "le", "di", "del", "dello", "della", "dei", "degli", "delle",
  "che", "e", "è", "con", "nel", "nella", "nei", "negli", "nelle", "al", "alla",
  "quali", "quale", "quanti", "quante", "quanto", "mostra", "mostrami", "dammi", "vendite",
  "anno", "anni", "mese", "mesi", "mi", "un", "una", "sono", "ci", "cosa", "come", "dove",
  "ogni", "canale", "grafico", "torta", "barre", "linee", "rispetto", "tra", "fra",
]);
const ENGLISH = new Set([
  "the", "of", "and", "by", "for", "what", "which", "how", "show", "give", "sales", "year",
  "years", "month", "months", "me", "an", "is", "are", "with", "to", "each", "channel",
  "chart", "pie", "bars", "lines", "than", "between", "from", "top",
]);

/** Guess whether a question is in Italian or in English (English when in doubt). */
export function guessLanguage(text: string): Language {
  // column and table names (TOTAL_SALES, CHANNEL_NAME) are English in any language
  const prose = text.replace(/\b\w*_\w*\b|\b[A-Z0-9]{2,}\b/g, " ").toLowerCase();
  const words = prose.match(/[\p{L}]+/gu) ?? [];
  let italian = /[àèéìòù]/.test(prose) ? 1 : 0;
  let english = 0;
  for (const word of words) {
    if (ITALIAN.has(word)) italian += 1;
    if (ENGLISH.has(word)) english += 1;
  }
  return italian > english ? "it" : "en";
}
