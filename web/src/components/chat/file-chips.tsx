import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { FileTextIcon, Loader2Icon, NotebookPenIcon, XIcon } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import type { DraftFile } from "@/hooks/use-file-draft";
import { fileUrl, saveFile } from "@/lib/api";
import { fileSize, fileSummary } from "@/lib/files";

const CHIP = "flex max-w-full items-center gap-2.5 rounded-xl border border-border bg-popover py-2 pl-3";

/** Arquivos que vão com a mensagem. */
export function FileDraft({ files, onRemove }: { files: DraftFile[]; onRemove: (file: DraftFile) => void }) {
  if (!files.length) return null;
  return (
    <ul aria-label="Arquivos anexados" className="flex w-full flex-wrap gap-2.5 px-4 pt-4">
      {files.map((item) => (
        <li key={item.key} className={`${CHIP} pr-1`}>
          {item.file ? (
            <FileTextIcon className="size-4 shrink-0 text-ice" aria-hidden="true" />
          ) : (
            <Loader2Icon className="size-4 shrink-0 animate-spin text-muted-foreground motion-reduce:animate-none" aria-hidden="true" />
          )}
          <span className="min-w-0">
            <span className="block max-w-52 truncate text-[13px]" title={item.name}>{item.name}</span>
            <span className="block text-xs text-subtle-foreground" role={item.file ? undefined : "status"}>
              {item.file ? fileSummary(item.file) : `${fileSize(item.size)} · lendo…`}
            </span>
          </span>
          <button
            type="button"
            aria-label={`Remover ${item.name}`}
            onClick={() => onRemove(item)}
            className="relative inline-flex size-8 shrink-0 items-center justify-center rounded-full text-muted-foreground after:absolute after:-inset-1.5 after:content-[''] hover:bg-muted hover:text-foreground"
          >
            <XIcon className="size-3.5" aria-hidden="true" />
          </button>
        </li>
      ))}
    </ul>
  );
}

export interface SentFileData {
  id?: string;
  name?: string;
  size?: number;
  pages?: number | null;
}

/** Arquivo já enviado, no histórico: abre o original e pode ir para o vault antes de vencer. */
export function SentFile({ file, canSave }: { file: SentFileData; canSave: boolean }) {
  const [saved, setSaved] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => saveFile(file.id ?? ""),
    onSuccess: ({ path }) => {
      setSaved(path);
      toast.success(`Salvo no vault: ${path}`);
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : String(error)),
  });
  const name = file.name ?? "arquivo";
  return (
    <div className={`${CHIP} pr-2`}>
      <FileTextIcon className="size-4 shrink-0 text-ice" aria-hidden="true" />
      <span className="min-w-0">
        {file.id ? (
          <a href={fileUrl(file.id)} download={name} className="block max-w-60 truncate text-[13px] underline-offset-2 hover:underline" title={`Baixar ${name}`}>
            {name}
          </a>
        ) : (
          <span className="block max-w-60 truncate text-[13px]">{name}</span>
        )}
        {file.size != null ? <span className="block text-xs text-subtle-foreground">{fileSummary({ size: file.size, pages: file.pages ?? null })}</span> : null}
      </span>
      {file.id && canSave ? (
        <Button
          type="button"
          variant="ghost"
          disabled={save.isPending || saved !== null}
          onClick={() => save.mutate()}
          aria-label={`Salvar ${name} no vault`}
          title={saved ? `Salvo em ${saved}` : "Os anexos são apagados depois de 30 dias"}
          className="h-11 shrink-0 gap-1.5 rounded-lg px-2.5 text-xs text-muted-foreground md:h-8"
        >
          <NotebookPenIcon className="size-4 sm:size-3.5" aria-hidden="true" />
          <span className="hidden sm:inline">{saved ? "Salvo" : "Salvar no vault"}</span>
        </Button>
      ) : null}
    </div>
  );
}
