// Arquivos da Conversa: o que é aceito e como descrever.
import type { ChatFile } from "./api";

export const MAX_FILES = 3;
export const MAX_FILE_BYTES = 20 * 1024 * 1024;
export const FILE_EXTENSIONS = [".pdf", ".docx", ".xlsx", ".pptx", ".csv", ".txt", ".md"];

/** Tudo que não é imagem num soltar, colar ou seletor. O servidor explica o que não aceita. */
export function documentFiles(list: Iterable<File> | ArrayLike<File> | null | undefined): File[] {
  return Array.from(list ?? []).filter((file) => !file.type.startsWith("image/"));
}

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${Math.round(kb)} KB`;
  return `${(kb / 1024).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} MB`;
}

/** "4 páginas · 120 KB · lido por partes" */
export function fileSummary(file: Pick<ChatFile, "size" | "pages"> & { inline?: boolean }): string {
  return [
    file.pages ? `${file.pages} ${file.pages === 1 ? "página" : "páginas"}` : null,
    fileSize(file.size),
    file.inline === false ? "lido por partes" : null,
  ].filter(Boolean).join(" · ");
}
