import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronRightIcon, CornerLeftUpIcon, FolderIcon } from "lucide-react";
import { PRIMARY, errorText } from "@/components/folders/shared";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { FOLDERS_KEY } from "@/hooks/use-shell-data";
import { browseFolders, connectFolder, type FolderMode } from "@/lib/api";

const MODES: { id: FolderMode; title: string; help: string }[] = [
  { id: "read", title: "Só leitura", help: "O NICKEL lê os arquivos e propõe o contexto. Ele só grava o que você aprovar." },
  { id: "write", title: "Lê e escreve", help: "Depois que você aprova um plano, ele muda os arquivos sozinho. Cada mudança guarda uma cópia e pode ser desfeita." },
];

/** Escolha da pasta: navegar ou colar o caminho. O navegador não entrega caminhos do disco, por isso quem lista é o NICKEL. */
export function ConnectDialog({ open, onClose, onConnected }: { open: boolean; onClose: () => void; onConnected: (id: string) => void }) {
  const queryClient = useQueryClient();
  const [at, setAt] = useState("");
  const [path, setPath] = useState("");
  const [mode, setMode] = useState<FolderMode>("read");
  const here = useQuery({ queryKey: ["folders-browse", at], queryFn: () => browseFolders(at), enabled: open, retry: false, placeholderData: (old) => old });
  const connect = useMutation({
    mutationFn: () => connectFolder(path.trim(), mode),
    onSuccess: (folder) => {
      void queryClient.invalidateQueries({ queryKey: FOLDERS_KEY });
      setPath("");
      onConnected(folder.id);
    },
  });
  const go = (next: string) => {
    setAt(next);
    setPath(next);
    connect.reset();
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (path.trim()) connect.mutate();
  };

  return (
    <Dialog open={open} onOpenChange={(value) => !value && onClose()}>
      <DialogContent className="max-h-[92svh] gap-4 overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Conectar pasta</DialogTitle>
          <DialogDescription>Escolha a pasta de um projeto. Arquivos com senhas e chaves, como o .env, nunca são lidos.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="flex min-w-0 flex-col gap-4">
          <label className="flex flex-col gap-1.5 text-[13px] text-muted-foreground">
            Caminho
            <Input
              value={path}
              onChange={(e) => {
                setPath(e.currentTarget.value);
                connect.reset();
              }}
              placeholder="D:\Projetos\meu-app"
              spellCheck={false}
              autoComplete="off"
              className="h-11 font-mono text-[13px] text-foreground"
            />
          </label>
          <div className="rounded-xl border border-border-soft">
            <div className="flex min-h-11 items-center gap-2 border-b border-border-soft px-2">
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Subir uma pasta"
                disabled={here.data?.parent == null}
                onClick={() => go(here.data?.parent ?? "")}
                className="size-10"
              >
                <CornerLeftUpIcon aria-hidden="true" />
              </Button>
              <span className="min-w-0 truncate font-mono text-xs text-subtle-foreground">{here.data?.path || "Este computador"}</span>
            </div>
            {here.isError ? (
              <p className="p-3 text-[13px] text-destructive-foreground">{errorText(here.error)}</p>
            ) : (
              <ul aria-label="Subpastas" className="h-48 overflow-y-auto p-1">
                {here.data?.dirs.map((dir) => (
                  <li key={dir.path}>
                    <button
                      type="button"
                      onClick={() => go(dir.path)}
                      className="flex min-h-10 w-full items-center gap-2.5 rounded-lg px-2.5 text-left text-[13.5px] hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
                    >
                      <FolderIcon aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
                      <span className="min-w-0 flex-1 truncate">{dir.name}</span>
                      <ChevronRightIcon aria-hidden="true" className="size-4 shrink-0 text-subtle-foreground" />
                    </button>
                  </li>
                ))}
                {here.data && !here.data.dirs.length ? <li className="p-2.5 text-[13px] text-subtle-foreground">Sem subpastas.</li> : null}
              </ul>
            )}
          </div>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1.5 text-[13px] text-muted-foreground">Permissão</legend>
            {MODES.map((item) => (
              <label key={item.id} className="flex cursor-pointer gap-3 rounded-xl border border-border-soft p-3 has-checked:border-[#4b6478] has-checked:bg-secondary">
                <input type="radio" name="folder-mode" checked={mode === item.id} onChange={() => setMode(item.id)} className="mt-1 accent-[var(--ice)]" />
                <span>
                  <span className="block text-sm text-foreground">{item.title}</span>
                  <span className="block text-[12.5px] text-muted-foreground">{item.help}</span>
                </span>
              </label>
            ))}
          </fieldset>
          {connect.isError ? (
            <p role="alert" className="text-[13px] text-destructive-foreground">
              {errorText(connect.error)}
            </p>
          ) : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} className={PRIMARY}>
              Cancelar
            </Button>
            <Button type="submit" disabled={!path.trim() || connect.isPending} className={PRIMARY}>
              Conectar
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
