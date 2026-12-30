import { useState } from "react";
import { SearchIcon, SquarePenIcon } from "lucide-react";
import { Link, useLocation, useNavigate } from "react-router";
import { openChatSearch } from "@/components/chat-search";
import { ConversationMenu, conversationTitle } from "@/components/conversation-menu";
import { Button } from "@/components/ui/button";
import {
  SidebarGroup,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar";
import { WorkspaceDot, useWorkspaceLook } from "@/components/workspace-tag";
import { useConversations } from "@/hooks/use-shell-data";
import type { ConversationRow } from "@/lib/api";
import { NEW_CHAT, chatPath } from "@/lib/conversa-prefs";

const VISIBLE = 8;
const ICON_BUTTON = "size-9 text-subtle-foreground hover:text-foreground md:size-7";

function Row({ row }: { row: ConversationRow }) {
  const { pathname } = useLocation();
  const { setOpenMobile } = useSidebar();
  const { name } = useWorkspaceLook(row.workspace);
  const active = pathname === chatPath(row.id);
  const title = conversationTitle(row);
  return (
    <SidebarMenuItem>
      <SidebarMenuButton asChild isActive={active} className="h-auto min-h-11 gap-2.5 rounded-lg px-3 text-[13px] text-muted-foreground md:min-h-8">
        <Link to={chatPath(row.id)} aria-current={active ? "page" : undefined} title={`${title} · ${name}`} onClick={() => setOpenMobile(false)}>
          <WorkspaceDot id={row.workspace} />
          <span className="truncate">{title}</span>
          <span className="sr-only">, em {name}</span>
        </Link>
      </SidebarMenuButton>
      <ConversationMenu row={row} sidebar />
    </SidebarMenuItem>
  );
}

/** Conversas recentes de todos os workspaces; a cor diz de qual é. As de um só ficam na página dele. */
export function ConversationList() {
  const navigate = useNavigate();
  const { setOpenMobile } = useSidebar();
  const { data: rows } = useConversations();
  const [all, setAll] = useState(false);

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
        {shown?.map((row) => <Row key={row.id} row={row} />)}
      </SidebarMenu>
      {rows && rows.length > VISIBLE ? (
        <Button variant="ghost" size="sm" className="mt-0.5 justify-start px-3 text-xs text-subtle-foreground" onClick={() => setAll(!all)}>
          {all ? "Ver menos" : `Ver todas (${rows.length})`}
        </Button>
      ) : null}
    </SidebarGroup>
  );
}
