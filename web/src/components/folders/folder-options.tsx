import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { PRIMARY, errorText } from "@/components/folders/shared";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { FOLDERS_KEY } from "@/hooks/use-shell-data";
import { disconnectFolder, updateFolder, type FolderDetail } from "@/lib/api";

/** Permissão, comando de teste e desconectar. */
export function FolderOptions({ folder, open, onClose, onGone }: { folder: FolderDetail; open: boolean; onClose: () => void; onGone: () => void }) {
  const queryClient = useQueryClient();
  const [command, setCommand] = useState(folder.test_command);
  const refresh = () => queryClient.invalidateQueries({ queryKey: FOLDERS_KEY });
  const fail = (error: unknown) => toast.error(errorText(error));
  const change = useMutation({ mutationFn: (body: Parameters<typeof updateFolder>[1]) => updateFolder(folder.id, body), onSuccess: refresh, onError: fail });
  const leave = useMutation({
    mutationFn: () => disconnectFolder(folder.id),
    onSuccess: () => {
      void refresh();
      onGone();
    },
    onError: fail,
  });
  return (
    <Dialog open={open} onOpenChange={(value) => !value && onClose()}>
      <DialogContent className="gap-5 sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{folder.name}</DialogTitle>
          <DialogDescription className="font-mono text-xs break-all">{folder.path}</DialogDescription>
        </DialogHeader>
        <label className="flex items-start gap-4">
          <span className="flex-1">
            <span className="block text-sm text-foreground">Deixar o NICKEL escrever</span>
            <span className="block text-[12.5px] text-muted-foreground">Ele muda os arquivos depois que você aprova um plano. Cada mudança guarda uma cópia por 30 dias.</span>
          </span>
          <Switch checked={folder.mode === "write"} disabled={change.isPending} onCheckedChange={(on) => change.mutate({ mode: on ? "write" : "read" })} />
        </label>
        <form
          className="flex flex-col gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            change.mutate({ test_command: command }, { onSuccess: () => toast.success(command.trim() ? "Comando de teste guardado." : "Testes desligados.") });
          }}
        >
          <label htmlFor="folder-test" className="text-sm text-foreground">
            Comando de teste
          </label>
          <p className="text-[12.5px] text-muted-foreground">Roda no seu PC depois de cada tarefa, com o código que o NICKEL acabou de escrever. Vazio = ele não roda nada.</p>
          <div className="flex gap-2">
            <Input id="folder-test" value={command} onChange={(e) => setCommand(e.currentTarget.value)} placeholder={folder.test_suggestion || "npm test"} spellCheck={false} className="h-11 font-mono text-[13px]" />
            <Button type="submit" variant="outline" disabled={change.isPending || command.trim() === folder.test_command} className={PRIMARY}>
              Guardar
            </Button>
          </div>
          {folder.test_suggestion && !command ? (
            <button type="button" onClick={() => setCommand(folder.test_suggestion)} className="min-h-9 self-start text-[12.5px] text-ring hover:underline">
              Usar {folder.test_suggestion}
            </button>
          ) : null}
        </form>
        <AlertDialog>
          <AlertDialogTrigger asChild>
            <Button type="button" variant="outline" className={`${PRIMARY} self-start text-destructive-foreground`}>
              Desconectar pasta
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Desconectar {folder.name}?</AlertDialogTitle>
              <AlertDialogDescription>Os arquivos da pasta ficam como estão. O NICKEL esquece os trabalhos feitos nela, e eles não poderão mais ser desfeitos por aqui.</AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancelar</AlertDialogCancel>
              <AlertDialogAction onClick={() => leave.mutate()}>Desconectar</AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </DialogContent>
    </Dialog>
  );
}
