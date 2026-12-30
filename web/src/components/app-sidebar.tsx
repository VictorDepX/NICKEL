import { Link, useLocation } from "react-router";
import { Bell, Brain, CalendarClock, Folder, Home, Activity, MessageSquare, PanelLeft, Plug, Settings2, type LucideIcon } from "lucide-react";
import { useAppState } from "@/hooks/use-app-state";
import { useFolders, useReminders, useWorkspaces } from "@/hooks/use-shell-data";
import { Button } from "@/components/ui/button";
import { MODEL_STATE } from "@/components/model-control";
import { ConversationList } from "@/components/conversation-list";
import { StatusDot } from "@/components/status-dot";
import { WorkspaceDot } from "@/components/workspace-tag";
import { workspacePath } from "@/lib/conversa-prefs";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar";
import { cn } from "@/lib/utils";

interface NavEntry {
  to: string;
  label: string;
  icon: LucideIcon;
}

const NAV: NavEntry[] = [
  { to: "/", label: "Início", icon: Home },
  { to: "/conversa", label: "Conversa", icon: MessageSquare },
  { to: "/pastas", label: "Pastas", icon: Folder },
  { to: "/rotinas", label: "Rotinas", icon: CalendarClock },
  { to: "/lembretes", label: "Lembretes", icon: Bell },
  { to: "/memoria", label: "Memória", icon: Brain },
  { to: "/monitor", label: "Monitor", icon: Activity },
  { to: "/conectores", label: "Conectores", icon: Plug },
  { to: "/configuracoes", label: "Configurações", icon: Settings2 },
];

const itemClass =
  "h-auto min-h-11 gap-[11px] md:min-h-10 rounded-[10px] px-3 py-0 text-muted-foreground hover:bg-muted hover:text-foreground " +
  "data-[active=true]:bg-sidebar-accent data-[active=true]:font-normal data-[active=true]:text-foreground " +
  "data-[active=true]:shadow-[inset_0_0_0_1px_#26282f] [&>svg]:size-[18px] " +
  "group-data-[collapsible=icon]:size-11! group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:rounded-lg group-data-[collapsible=icon]:p-0!";

function isActive(pathname: string, to: string): boolean {
  return to === "/" ? pathname === "/" : pathname === to || pathname.startsWith(`${to}/`);
}

export function AppSidebar() {
  const { pathname } = useLocation();
  const { toggleSidebar, setOpenMobile } = useSidebar();
  const { data: appState } = useAppState();
  const { data: reminders } = useReminders();
  const { data: workspaces } = useWorkspaces();
  const { data: folders } = useFolders();
  const folderSign = folders?.some((f) => f.status === "working") ? "working" : folders?.some((f) => f.status === "proposal") ? "proposal" : null;

  const badConnectors = appState?.connectors.filter((c) => c.level === "bad").length ?? 0;
  const reminderCount = reminders?.length ?? 0;
  const runtime = appState?.llm.runtime;
  const llmLevel = runtime ? (runtime.state === "ready" ? "ok" : "rest") : appState?.llm.ok ? "ok" : "bad";
  const model = appState?.llm.model || "Modelo local";

  return (
    <Sidebar collapsible="icon" aria-label="Menu principal">
      <SidebarHeader className="px-3 pt-5 pb-3">
        <div className="flex items-center justify-between group-data-[collapsible=icon]:justify-center">
          <span className="pl-3 text-[13.5px] font-bold tracking-[0.16em] group-data-[collapsible=icon]:hidden">NICKEL</span>
          <Button
            variant="ghost"
            size="icon"
            className="size-11 rounded-lg text-muted-foreground"
            aria-label="Recolher ou expandir menu"
            onClick={toggleSidebar}
          >
            <PanelLeft className="size-[18px]" strokeWidth={1.7} />
          </Button>
        </div>
      </SidebarHeader>

      <SidebarContent className="gap-0 px-3">
        <SidebarMenu className="gap-1" aria-label="Seções">
          {NAV.map(({ to, label, icon: Icon }) => {
            const active = isActive(pathname, to);
            return (
              <SidebarMenuItem key={to}>
                <SidebarMenuButton asChild isActive={active} tooltip={label} className={itemClass}>
                  <Link to={to} aria-current={active ? "page" : undefined} onClick={() => setOpenMobile(false)}>
                    <Icon strokeWidth={1.7} />
                    <span className="flex-1">{label}</span>
                    {to === "/pastas" && folderSign ? (
                      <span
                        role="img"
                        aria-label={folderSign === "working" ? "Trabalhando agora" : "Esperando sua aprovação"}
                        title={folderSign === "working" ? "Trabalhando agora" : "Esperando sua aprovação"}
                        className="mr-1 size-2 rounded-full group-data-[collapsible=icon]:hidden"
                        style={folderSign === "working" ? { background: "var(--ice)", animation: "nk-pulse 1.2s ease-in-out infinite" } : { background: "var(--warning)" }}
                      />
                    ) : null}
                    {to === "/lembretes" && reminderCount > 0 ? (
                      <span
                        className="rounded-full bg-secondary px-2 text-[11px] leading-5 text-foreground group-data-[collapsible=icon]:hidden"
                        aria-label={`${reminderCount} lembretes`}
                      >
                        {reminderCount}
                      </span>
                    ) : null}
                    {to === "/conectores" && badConnectors > 0 ? (
                      <span className="text-[11.5px] text-destructive-foreground group-data-[collapsible=icon]:hidden">
                        {badConnectors} fora
                      </span>
                    ) : null}
                  </Link>
                </SidebarMenuButton>
              </SidebarMenuItem>
            );
          })}
        </SidebarMenu>

        <ConversationList />

        <SidebarGroup className="mt-5 p-0">
          <SidebarGroupLabel className="h-auto px-3 pb-2 text-[11px] font-normal tracking-[0.12em] text-subtle-foreground uppercase">
            Workspaces
          </SidebarGroupLabel>
          <SidebarMenu className="gap-1" aria-label="Workspaces">
            {workspaces?.items.map((ws) => {
              const active = pathname === workspacePath(ws.id);
              return (
                <SidebarMenuItem key={ws.id}>
                  <SidebarMenuButton asChild isActive={active} tooltip={ws.name} className={itemClass}>
                    <Link to={workspacePath(ws.id)} aria-current={active ? "page" : undefined} onClick={() => setOpenMobile(false)}>
                      <WorkspaceDot id={ws.id} className="mx-[5px]" />
                      <span className="flex-1">{ws.name}</span>
                      {ws.conversations ? (
                        <span
                          className="text-[11.5px] text-subtle-foreground group-data-[collapsible=icon]:hidden"
                          aria-label={`${ws.conversations} ${ws.conversations === 1 ? "conversa" : "conversas"}`}
                        >
                          {ws.conversations}
                        </span>
                      ) : null}
                    </Link>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              );
            })}
          </SidebarMenu>
        </SidebarGroup>
      </SidebarContent>

      <SidebarFooter className="p-3 pb-4">
        <div
          className={cn(
            "flex items-center gap-3 rounded-xl border border-sidebar-border bg-card px-3 py-2.5",
            "group-data-[collapsible=icon]:size-11 group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:p-0",
          )}
        >
          <StatusDot level={llmLevel} />
          <div className="min-w-0 group-data-[collapsible=icon]:hidden">
            <p className="truncate text-[13px] text-foreground">{model}</p>
            <p className="font-mono text-[11px] text-subtle-foreground">{runtime ? MODEL_STATE[runtime.state] : "llama.cpp · local"}</p>
          </div>
        </div>
      </SidebarFooter>
    </Sidebar>
  );
}
