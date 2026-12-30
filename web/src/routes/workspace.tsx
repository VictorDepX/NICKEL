import { MessageSquareIcon, SquarePenIcon } from "lucide-react";
import { Link, useParams } from "react-router";
import { ConversationMenu, conversationTitle } from "@/components/conversation-menu";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { WorkspaceDot } from "@/components/workspace-tag";
import { useConversations, useWorkspaces } from "@/hooks/use-shell-data";
import { useOpenContinuous } from "@/hooks/use-open-continuous";
import type { ConversationRow, Workspace as WorkspaceInfo } from "@/lib/api";
import { messageTime } from "@/lib/chat-turn";
import { chatPath, newChatIn } from "@/lib/conversa-prefs";

const TOOLS: Record<string, string> = {
  notes: "notas",
  web: "internet",
  email: "e-mail",
  calendar: "agenda",
  reminder: "lembretes",
  memory: "memória",
  spotify: "Spotify",
  routine: "rotinas",
  file: "arquivos",
  music: "reconhecer música",
};

function toolsText(tools: string[] | null): string {
  if (tools === null) return "todas as ferramentas";
  const names = [...new Set(tools.map((tool) => TOOLS[tool.split("_")[0]] ?? tool))];
  return names.length ? names.join(", ") : "só conversa, sem ferramentas";
}

function Profile({ workspace }: { workspace: WorkspaceInfo }) {
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-border-soft bg-card px-4 py-3 text-[13px] text-muted-foreground">
      <p>
        <span className="text-foreground">Usa:</span> {toolsText(workspace.tools)}
      </p>
      {workspace.notes_dir ? (
        <p className="break-words">
          <span className="text-foreground">Guarda notas em:</span> {workspace.notes_dir}
        </p>
      ) : null}
      {workspace.instructions ? (
        <Collapsible>
          <CollapsibleTrigger asChild>
            <Button variant="link" size="sm" className="h-auto min-h-11 px-0 text-[13px] text-ice md:min-h-0">
              Instruções
            </Button>
          </CollapsibleTrigger>
          <CollapsibleContent>
            <p className="mt-2 max-h-80 overflow-y-auto break-words whitespace-pre-wrap">{workspace.instructions}</p>
            <p className="mt-3 text-xs text-subtle-foreground">
              Para mudar, edite <code className="font-mono">{workspace.id}.md</code> na pasta dos workspaces. Vale na próxima mensagem.
            </p>
          </CollapsibleContent>
        </Collapsible>
      ) : null}
    </div>
  );
}

function Filed({ rows }: { rows: ConversationRow[] }) {
  if (!rows.length) {
    return (
      <p className="py-6 text-sm text-muted-foreground">
        Nenhuma ainda. Uma conversa nova vem para cá quando o primeiro pedido combina com este workspace, ou quando você a cria daqui.
      </p>
    );
  }
  return (
    <ul className="flex flex-col divide-y divide-border-soft">
      {rows.map((row) => (
        <li key={row.id} className="flex items-center gap-2">
          <Link
            to={chatPath(row.id)}
            className="flex min-h-12 min-w-0 flex-1 items-center gap-3 rounded-lg px-2 text-sm text-foreground outline-none hover:bg-muted focus-visible:ring-[3px] focus-visible:ring-ring/40"
          >
            <span className="min-w-0 flex-1 truncate">{conversationTitle(row)}</span>
            <span className="shrink-0 font-mono text-[11px] text-subtle-foreground">{messageTime(row.updated_at)}</span>
          </Link>
          <ConversationMenu row={row} />
        </li>
      ))}
    </ul>
  );
}

/** Um workspace, como um Projeto do Claude: o que ele é e as conversas guardadas nele. */
export default function Workspace() {
  const { id = "" } = useParams();
  const { data, isPending } = useWorkspaces();
  const { data: rows, isError } = useConversations(id);
  const open = useOpenContinuous();
  const workspace = data?.items.find((ws) => ws.id === id);

  if (!workspace) {
    return (
      <section className="mx-auto w-full max-w-3xl px-4 py-10 md:px-6" aria-label="Workspace" aria-busy={isPending}>
        {isPending ? null : <p className="text-sm text-muted-foreground">Este workspace não existe mais.</p>}
      </section>
    );
  }
  return (
    <section className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-8 md:px-6" aria-label={`Workspace ${workspace.name}`}>
      <header className="flex flex-col gap-2">
        <h1 className="flex items-center gap-3 text-xl font-semibold tracking-tight">
          <WorkspaceDot id={workspace.id} className="size-3" />
          {workspace.name}
        </h1>
        {workspace.description ? <p className="text-sm text-muted-foreground">{workspace.description}</p> : null}
      </header>
      <div className="flex flex-wrap gap-2">
        <Button asChild className="h-11 md:h-9">
          <Link to={newChatIn(workspace.id)}>
            <SquarePenIcon aria-hidden="true" /> Nova conversa aqui
          </Link>
        </Button>
        <Button
          variant="outline"
          className="h-11 md:h-9"
          disabled={open.isPending}
          title="A de sempre, que também recebe o que chega pelo WhatsApp e pela voz"
          onClick={() => open.mutate(workspace.id)}
        >
          <MessageSquareIcon aria-hidden="true" /> Conversa contínua
        </Button>
      </div>
      <Profile workspace={workspace} />
      <div>
        <h2 className="pb-2 text-[11px] tracking-[0.12em] text-subtle-foreground uppercase">
          Conversas guardadas aqui{rows?.length ? ` · ${rows.length}` : ""}
        </h2>
        {isError ? <p className="text-sm text-destructive-foreground">Não foi possível carregar as conversas.</p> : rows ? <Filed rows={rows} /> : null}
      </div>
    </section>
  );
}
