import { ChevronDownIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useWorkspaces } from "@/hooks/use-shell-data";
import { cn } from "@/lib/utils";

const FIXED: Record<string, string> = {
  geral: "var(--ice)",
  "rpg-coc": "var(--phase-tool)",
  codigo: "var(--phase-thinking)",
  prospeccao: "var(--ws-pink)",
};
// Sem o verde e o vermelho, que na tela querem dizer "pronto" e "erro".
const CYCLE = ["var(--ws-teal)", "var(--ws-yellow)", "var(--ws-pink)"];

/** Nome e cor de um workspace. A cor vem da posição na lista, igual em todas as telas. */
export function useWorkspaceLook(id: string | null | undefined): { name: string; color: string } {
  const { data } = useWorkspaces();
  const index = data?.items.findIndex((ws) => ws.id === id) ?? -1;
  return {
    name: index < 0 ? (id ?? "") : data!.items[index].name,
    color: FIXED[id ?? ""] ?? (index < 0 ? "var(--subtle-foreground)" : CYCLE[index % CYCLE.length]),
  };
}

export function WorkspaceDot({ id, className }: { id: string | null | undefined; className?: string }) {
  const { color } = useWorkspaceLook(id);
  return <span aria-hidden="true" className={cn("size-2 shrink-0 rounded-[3px]", className)} style={{ background: color }} />;
}

export function WorkspaceTag({ id, className }: { id: string; className?: string }) {
  const { name } = useWorkspaceLook(id);
  return (
    <span className={cn("inline-flex min-w-0 items-center gap-1.5", className)}>
      <WorkspaceDot id={id} />
      <span className="truncate">{name}</span>
    </span>
  );
}

const AUTO = "auto";

interface WorkspacePickerProps {
  /** Workspace mostrado no botão; vazio = ainda sem escolha. */
  current: string;
  /** Escolhido pelo usuário; `null` = o NICKEL escolhe. */
  chosen: string | null;
  /** Mostra a opção "Automático". */
  auto?: boolean;
  label: string;
  onPick: (workspace: string | null) => void;
  disabled?: boolean;
}

/** Troca o workspace: de uma conversa nova, de uma aberta (que muda de lugar) ou da contínua. */
export function WorkspacePicker({ current, chosen, auto = false, label, onPick, disabled }: WorkspacePickerProps) {
  const { data } = useWorkspaces();
  const { name } = useWorkspaceLook(current);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          disabled={disabled}
          aria-label={`${label}: ${name || "automático"}`}
          className="-ml-2 h-9 max-w-full min-w-0 gap-2 px-2 text-[13px] sm:ml-0 sm:max-w-48 font-normal text-muted-foreground md:h-8"
        >
          {current ? <WorkspaceDot id={current} /> : null}
          <span className="truncate">{name || "Automático"}</span>
          <ChevronDownIcon className="size-3.5 opacity-70" aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-w-72">
        <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">{label}</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={chosen ?? AUTO} onValueChange={(value) => onPick(value === AUTO ? null : value)}>
          {auto ? (
            <>
              <DropdownMenuRadioItem value={AUTO}>
                <span>
                  Automático
                  <span className="block text-xs text-muted-foreground">O NICKEL escolhe a cada pedido</span>
                </span>
              </DropdownMenuRadioItem>
              <DropdownMenuSeparator />
            </>
          ) : null}
          {data?.items.map((ws) => (
            <DropdownMenuRadioItem key={ws.id} value={ws.id}>
              <WorkspaceTag id={ws.id} />
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
