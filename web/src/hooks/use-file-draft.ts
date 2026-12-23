import { useCallback, useRef, useState } from "react";
import { toast } from "sonner";
import { deleteFile, uploadFile, type ChatFile } from "@/lib/api";
import { MAX_FILE_BYTES, MAX_FILES, documentFiles } from "@/lib/files";

export interface DraftFile {
  key: string;
  name: string;
  size: number;
  /** Ausente enquanto o servidor lê o arquivo. */
  file?: ChatFile;
}

const quietly = (promise: Promise<unknown>) => void promise.catch(() => undefined); // vence sozinho em 30 dias

/** Arquivos anexados à mensagem que está sendo escrita. Sobem na hora: um arquivo ilegível avisa antes do envio. */
export function useFileDraft() {
  const [files, setFiles] = useState<DraftFile[]>([]);
  const nextKey = useRef(0);
  const live = useRef(new Set<string>()); // o que ainda está no rascunho, mesmo antes do próximo render

  const drop = useCallback((key: string) => {
    live.current.delete(key);
    setFiles((current) => current.filter((item) => item.key !== key));
  }, []);

  const add = useCallback(async (list: Iterable<File> | ArrayLike<File> | null | undefined) => {
    const incoming = documentFiles(list);
    const room = Math.max(0, MAX_FILES - live.current.size);
    if (incoming.length > room) toast.warning(`Até ${MAX_FILES} arquivos por mensagem.`);
    await Promise.all(
      incoming.slice(0, room).map(async (source) => {
        if (source.size > MAX_FILE_BYTES) {
          toast.error(`${source.name}: o limite é ${MAX_FILE_BYTES / 1024 / 1024} MB.`);
          return;
        }
        const key = String(nextKey.current++);
        live.current.add(key);
        setFiles((current) => [...current, { key, name: source.name, size: source.size }]);
        try {
          const file = await uploadFile(source);
          if (live.current.has(key)) setFiles((current) => current.map((item) => (item.key === key ? { ...item, file } : item)));
          else quietly(deleteFile(file.id)); // removido enquanto subia
        } catch (error) {
          drop(key);
          toast.error(`${source.name}: ${error instanceof Error ? error.message : String(error)}`);
        }
      }),
    );
  }, [drop]);

  const remove = useCallback((item: DraftFile) => {
    drop(item.key);
    if (item.file) quietly(deleteFile(item.file.id));
  }, [drop]);

  /** Troca o rascunho inteiro: vazio ao enviar, os mesmos de volta se o envio falhar. */
  const set = useCallback((items: DraftFile[]) => {
    live.current = new Set(items.map((item) => item.key));
    setFiles(items);
  }, []);

  return { files, add, remove, set, full: files.length >= MAX_FILES, busy: files.some((item) => !item.file) };
}
