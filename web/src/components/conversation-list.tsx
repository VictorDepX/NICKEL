import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { DownloadIcon, MoreHorizontalIcon, PencilIcon, SearchIcon, SquarePenIcon, Trash2Icon } from "lucide-react";
import { Link, useLocation, useNavigate } from "react-router";
import { toast } from "sonner";
import { openChatSearch } from "@/components/chat-search";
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
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import {
  SidebarGroup,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar";
import { CONVERSATIONS_KEY, useConversations } from "@/hooks/use-shell-data";
import { conversationExportUrl, deleteConversation, renameConversation, type ConversationRow } from "@/lib/api";
import { NEW_CHAT, chatPath } from "@/lib/conversa-prefs";

const VISIBLE = 8;
const ICON_BUTTON = "size-9 text-subtle-foreground hover:text-foreground md:size-7";
const failed = (what: string) => (error: unknown) =>
  void toast.error(`Falha ao ${what}: ${error instanceof Error ? error.message : String(error)}`);

/** Conversas avulsas da área ativa. As mais antigas ficam em "Ver todas" ou na busca. */
export function ConversationList({ workspace }: { workspace: string | undefined }) {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const { setOpenMobile } = useSidebar();
  const queryClient = useQueryClient();
  const { data: rows } = useConversations(workspace);
  const [all, setAll] = useState(false);
  const [renaming, setRenaming] = useState<ConversationRow | null>(null);
  const [name, setName] = useState("");
  const [deleting, setDeleting] = useState<ConversationRow | null>(null);

  const refresh = () => void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY });
  const rename = useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) => renameConversation(id, title),
    onSuccess: () => setRenaming(null),
    onError: failed("renomear"),
    onSettled: refresh,
  });
  const remove = useMutation({
    mutationFn: (row: ConversationRow) => deleteConversation(row.id),
    onSuccess: (_result, row) => {
      if (pathname === chatPath(row.id)) navigate(chatPath(null));
      toast.success("Conversa apagada.");
    },
    onError: failed("apagar"),
    onSettled: refresh,
  });

  const submitName = (event: FormEvent) => {
    event.preventDefault();
    if (renaming && name.trim()) rename.mutate({ id: renaming.id, title: name.trim() });
  };

  const shown = all ? rows : rows?.slice(0, VISIBLE);
  return (
    <SidebarGroup className="mt-5 p-0 group-data-[collapsible=icon]:hidden">
      <div className="flex items-center pb-1">
        <SidebarGroupLabel className="h-auto flex-1 px-3 text-[11px] font-normal tracking-[0.12em] text-subtle-foreground uppercase">
          Conversas
        </SidebarGroupLabel>
        <Button variant="ghost" size="icon" className={ICON_BUTTON} aria-label="Buscar (Ctrl+K)" title="Buscar (Ctrl+K)" onClick={openChatSearch}>
          <SearchIcon className="size-3.5" aria-hidden="true" />
        </Button>
        <Button
          variant="ghost"
          size="icon"
          className={ICON_BUTTON}
          aria-label="Criar conversa"
          title="Nova conversa"
          onClick={() => {
            navigate(chatPath(NEW_CHAT));
            setOpenMobile(false);
          }}
        >
          <SquarePenIcon className="size-3.5" aria-hidden="true" />
        </Button>
      </div>
      {rows && !rows.length ? <p className="px-3 text-xs text-subtle-foreground">Nenhuma ainda.</p> : null}
      <SidebarMenu className="gap-0.5" aria-label="Conversas">
        {shown?.map((row) => {
          const active = pathname === chatPath(row.id);
          const title = row.title || "Sem título";
          return (
            <SidebarMenuItem key={row.id}>
              <SidebarMenuButton asChild isActive={active} className="h-auto min-h-11 rounded-lg px-3 text-[13px] text-muted-foreground md:min-h-8">
                <Link to={chatPath(row.id)} aria-current={active ? "page" : undefined} title={title} onClick={() => setOpenMobile(false)}>
                  <span className="truncate">{title}</span>
                </Link>
              </SidebarMenuButton>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <SidebarMenuAction showOnHover aria-label={`Opções de ${title}`} className="top-1/2 -translate-y-1/2">
                    <MoreHorizontalIcon aria-hidden="true" />
                  </SidebarMenuAction>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start" side="right">
                  <DropdownMenuItem
                    onSelect={() => {
                      setName(row.title);
                      setRenaming(row);
                    }}
                  >
                    <PencilIcon aria-hidden="true" /> Renomear
                  </DropdownMenuItem>
                  <DropdownMenuItem asChild>
                    <a href={conversationExportUrl(row.id)} download>
                      <DownloadIcon aria-hidden="true" /> Baixar em Markdown
                    </a>
                  </DropdownMenuItem>
                  <DropdownMenuItem variant="destructive" onSelect={() => setDeleting(row)}>
                    <Trash2Icon aria-hidden="true" /> Apagar
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </SidebarMenuItem>
          );
        })}
      </SidebarMenu>
      {rows && rows.length > VISIBLE ? (
        <Button variant="ghost" size="sm" className="mt-0.5 justify-start px-3 text-xs text-subtle-foreground" onClick={() => setAll(!all)}>
          {all ? "Ver menos" : `Ver todas (${rows.length})`}
        </Button>
      ) : null}

      <Dialog open={renaming !== null} onOpenChange={(open) => !open && setRenaming(null)}>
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

      <AlertDialog open={deleting !== null} onOpenChange={(open) => !open && setDeleting(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Apagar “{deleting?.title || "Sem título"}”?</AlertDialogTitle>
            <AlertDialogDescription>
              As mensagens somem do NICKEL e não voltam. O registro das execuções no Monitor e as cópias diárias do banco
              vencem sozinhos.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancelar</AlertDialogCancel>
            <AlertDialogAction onClick={() => deleting && remove.mutate(deleting)}>Apagar</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </SidebarGroup>
  );
}
