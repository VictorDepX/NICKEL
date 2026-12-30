import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { DownloadIcon, FolderInputIcon, MoreHorizontalIcon, PencilIcon, Trash2Icon } from "lucide-react";
import { useLocation, useNavigate } from "react-router";
import { toast } from "sonner";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { SidebarMenuAction } from "@/components/ui/sidebar";
import { WorkspaceTag } from "@/components/workspace-tag";
import { CONVERSATIONS_KEY, WORKSPACES_KEY, useWorkspaces } from "@/hooks/use-shell-data";
import { conversationExportUrl, deleteConversation, moveConversation, renameConversation, type ConversationRow } from "@/lib/api";
import { chatPath } from "@/lib/conversa-prefs";

const failed = (what: string) => (error: unknown) =>
  void toast.error(`Falha ao ${what}: ${error instanceof Error ? error.message : String(error)}`);

export const conversationTitle = (row: ConversationRow) => row.title || "Sem título";

/** Atualiza as listas e a contagem por workspace depois de mover, renomear ou apagar. */
export function useRefreshConversations() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY });
    void queryClient.invalidateQueries({ queryKey: WORKSPACES_KEY });
  };
}

/** Renomear, mover de workspace, baixar e apagar uma conversa. */
export function ConversationMenu({ row, sidebar = false }: { row: ConversationRow; sidebar?: boolean }) {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const { data: workspaces } = useWorkspaces();
  const refresh = useRefreshConversations();
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState("");
  const [deleting, setDeleting] = useState(false);
  const title = conversationTitle(row);
  const others = workspaces?.items.filter((ws) => ws.id !== row.workspace) ?? [];

  const rename = useMutation({
    mutationFn: (value: string) => renameConversation(row.id, value),
    onSuccess: () => setRenaming(false),
    onError: failed("renomear"),
    onSettled: refresh,
  });
  const move = useMutation({
    mutationFn: (workspace: string) => moveConversation(row.id, workspace),
    onSuccess: (_row, workspace) => toast.success(`Conversa movida para ${workspaces?.items.find((ws) => ws.id === workspace)?.name ?? workspace}.`),
    onError: failed("mover"),
    onSettled: refresh,
  });
  const remove = useMutation({
    mutationFn: () => deleteConversation(row.id),
    onSuccess: () => {
      if (pathname === chatPath(row.id)) navigate(chatPath(null));
      toast.success("Conversa apagada.");
    },
    onError: failed("apagar"),
    onSettled: refresh,
  });

  const submitName = (event: FormEvent) => {
    event.preventDefault();
    if (name.trim()) rename.mutate(name.trim());
  };

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          {sidebar ? (
            <SidebarMenuAction showOnHover aria-label={`Opções de ${title}`} className="top-1/2 -translate-y-1/2">
              <MoreHorizontalIcon aria-hidden="true" />
            </SidebarMenuAction>
          ) : (
            <Button variant="ghost" size="icon" aria-label={`Opções de ${title}`} className="size-11 shrink-0 text-muted-foreground md:size-9">
              <MoreHorizontalIcon aria-hidden="true" />
            </Button>
          )}
        </DropdownMenuTrigger>
        <DropdownMenuContent align={sidebar ? "start" : "end"} side={sidebar ? "right" : "bottom"}>
          <DropdownMenuItem
            onSelect={() => {
              setName(row.title);
              setRenaming(true);
            }}
          >
            <PencilIcon aria-hidden="true" /> Renomear
          </DropdownMenuItem>
          {others.length ? (
            <DropdownMenuSub>
              <DropdownMenuSubTrigger className="gap-2 [&>svg:first-child]:size-4 [&>svg:first-child]:text-muted-foreground">
                <FolderInputIcon aria-hidden="true" /> Mover para
              </DropdownMenuSubTrigger>
              <DropdownMenuSubContent>
                {others.map((ws) => (
                  <DropdownMenuItem key={ws.id} onSelect={() => move.mutate(ws.id)}>
                    <WorkspaceTag id={ws.id} />
                  </DropdownMenuItem>
                ))}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
          ) : null}
          <DropdownMenuItem asChild>
            <a href={conversationExportUrl(row.id)} download>
              <DownloadIcon aria-hidden="true" /> Baixar em Markdown
            </a>
          </DropdownMenuItem>
          <DropdownMenuItem variant="destructive" onSelect={() => setDeleting(true)}>
            <Trash2Icon aria-hidden="true" /> Apagar
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <Dialog open={renaming} onOpenChange={setRenaming}>
        <DialogContent>
          <form onSubmit={submitName} className="flex flex-col gap-4">
            <DialogHeader>
              <DialogTitle>Renomear conversa</DialogTitle>
              <DialogDescription className="sr-only">Escreva o novo título</DialogDescription>
            </DialogHeader>
            <Input aria-label="Título" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} autoFocus />
            <DialogFooter>
              <Button type="submit" disabled={!name.trim() || rename.isPending}>
                Salvar
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <AlertDialog open={deleting} onOpenChange={setDeleting}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Apagar “{title}”?</AlertDialogTitle>
            <AlertDialogDescription>
              As mensagens somem do NICKEL e não voltam. O registro das execuções no Monitor e as cópias diárias do banco
              vencem sozinhos.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancelar</AlertDialogCancel>
            <AlertDialogAction onClick={() => remove.mutate()}>Apagar</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
