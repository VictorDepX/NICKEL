import { useEffect, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { MessageSquareIcon, PlusIcon } from "lucide-react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { WorkspaceTag } from "@/components/workspace-tag";
import { WORKSPACES_KEY, useWorkspaces } from "@/hooks/use-shell-data";
import { activateWorkspace, searchConversations, type SearchHit } from "@/lib/api";
import { messageTime } from "@/lib/chat-turn";
import { NEW_CHAT, chatPath } from "@/lib/conversa-prefs";

const OPEN_EVENT = "nickel:busca";
export const openChatSearch = () => window.dispatchEvent(new Event(OPEN_EVENT));

/** Ctrl+K: procura no texto de todas as conversas, de todas as áreas. */
export function ChatSearch() {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { data: workspaces } = useWorkspaces();

  useEffect(() => {
    const show = () => setOpen(true);
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen((value) => !value);
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener(OPEN_EVENT, show);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener(OPEN_EVENT, show);
    };
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => setQuery(text.trim()), 200);
    return () => clearTimeout(timer);
  }, [text]);

  const { data: hits, isFetching, isError } = useQuery({
    queryKey: ["chat-search", query],
    queryFn: () => searchConversations(query),
    enabled: open && query.length > 1,
    placeholderData: keepPreviousData,
  });

  const go = async (hit: SearchHit) => {
    setOpen(false);
    setText("");
    if (hit.conversation === null && workspaces && hit.workspace !== workspaces.active) {
      try {
        await activateWorkspace(hit.workspace);
        void queryClient.invalidateQueries({ queryKey: WORKSPACES_KEY });
        void queryClient.invalidateQueries({ queryKey: ["state"] });
      } catch {
        toast.error("Não foi possível abrir a área dessa conversa.");
        return;
      }
    }
    navigate(chatPath(hit.conversation));
  };

  const searched = query.length > 1;
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="overflow-hidden p-0" showCloseButton={false}>
      <DialogHeader className="sr-only">
        <DialogTitle>Buscar nas conversas</DialogTitle>
        <DialogDescription>Procura no texto de todas as conversas</DialogDescription>
      </DialogHeader>
      {/* A busca é do servidor: o filtro do cmdk esconderia resultados com acento. */}
      <Command shouldFilter={false}>
        <CommandInput value={text} onValueChange={setText} placeholder="Buscar nas conversas" />
        <CommandList>
          {searched && !isFetching ? (
            <CommandEmpty>{isError ? "A busca falhou." : "Nenhuma conversa com essas palavras."}</CommandEmpty>
          ) : null}
          <CommandGroup>
            <CommandItem
              value="nova"
              onSelect={() => {
                setOpen(false);
                navigate(chatPath(NEW_CHAT));
              }}
            >
              <PlusIcon aria-hidden="true" /> Nova conversa
            </CommandItem>
          </CommandGroup>
          {searched && hits?.length ? (
            <CommandGroup heading="Mensagens">
              {hits.map((hit) => (
                <CommandItem key={hit.id} value={String(hit.id)} onSelect={() => void go(hit)} className="items-start">
                  <MessageSquareIcon aria-hidden="true" className="mt-0.5" />
                  <span className="min-w-0 flex-1">
                    <span className="flex gap-2">
                      <span className="min-w-0 flex-1 truncate text-foreground">{hit.title || "Sem título"}</span>
                      <WorkspaceTag id={hit.workspace} className="shrink-0 text-[11px] text-subtle-foreground" />
                      <span className="shrink-0 font-mono text-[11px] text-subtle-foreground">{messageTime(hit.created_at)}</span>
                    </span>
                    <span className="line-clamp-2 text-xs text-muted-foreground">{hit.content}</span>
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
          ) : null}
        </CommandList>
      </Command>
      </DialogContent>
    </Dialog>
  );
}
