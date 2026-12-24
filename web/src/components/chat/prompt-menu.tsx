import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { PROMPTS_KEY } from "@/hooks/use-shell-data";
import { getPrompts, type SavedPrompt } from "@/lib/api";
import { cn, fold } from "@/lib/utils";

const LIST_ID = "prompts-salvos";

/** Menu que abre quando a mensagem é só `/` ou `/palavra`. Comandos de área (`/coc`) têm preferência. */
export function usePromptMenu(text: string, taken: string[], onPick: (prompt: SavedPrompt) => void) {
  const { data } = useQuery({ queryKey: PROMPTS_KEY, queryFn: getPrompts });
  const [index, setIndex] = useState(0);
  const [closed, setClosed] = useState<string | null>(null); // texto em que o usuário fechou com Esc
  const word = /^\/(\S*)$/.exec(text)?.[1];
  const query = word === undefined ? null : fold(word);

  const found = useMemo(() => {
    if (query === null || !data) return [];
    return data.filter((prompt) => fold(prompt.title).includes(query)).slice(0, 8);
  }, [data, query]);
  const open =
    query !== null && closed !== text && Boolean(data) && !(query && taken.some((name) => fold(name) === query)) && (found.length > 0 || !data?.length);
  useEffect(() => setIndex(0), [query]);

  const active = Math.min(index, Math.max(0, found.length - 1));
  const onKeyDown = (event: KeyboardEvent) => {
    if (!open || event.nativeEvent.isComposing) return;
    if (event.key === "Escape") {
      event.preventDefault();
      setClosed(text);
    } else if (!found.length) {
      return;
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setIndex((active + (event.key === "ArrowDown" ? 1 : found.length - 1)) % found.length);
    } else if ((event.key === "Enter" && !event.shiftKey) || event.key === "Tab") {
      event.preventDefault();
      onPick(found[active]);
    }
  };
  const field = open
    ? { "aria-controls": LIST_ID, "aria-activedescendant": found.length ? `${LIST_ID}-${found[active].id}` : undefined, "aria-expanded": true }
    : {};
  return { open, found, active, onPick, onKeyDown, field };
}

export function PromptMenu({ found, active, onPick }: Pick<ReturnType<typeof usePromptMenu>, "found" | "active" | "onPick">) {
  const current = useRef<HTMLLIElement>(null);
  useEffect(() => {
    current.current?.scrollIntoView?.({ block: "nearest" }); // devolve uma Promise no Chrome: não pode ser o retorno do efeito
  }, [active]);
  return (
    <div className="overflow-hidden rounded-xl border border-border bg-popover shadow-[var(--shadow-md)]">
      {found.length ? (
        <ul id={LIST_ID} role="listbox" aria-label="Prompts salvos" className="max-h-64 overflow-y-auto p-1">
          {found.map((prompt, i) => (
            <li
              key={prompt.id}
              ref={i === active ? current : undefined}
              id={`${LIST_ID}-${prompt.id}`}
              role="option"
              aria-selected={i === active}
              onMouseDown={(event) => event.preventDefault()} // o foco continua no campo
              onClick={() => onPick(prompt)}
              className={cn("flex min-h-11 cursor-pointer flex-col justify-center rounded-lg px-3 py-1.5 hover:bg-muted", i === active && "bg-accent")}
            >
              <span className="truncate text-sm text-foreground">{prompt.title}</span>
              <span className="truncate text-xs text-muted-foreground">{prompt.text}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="px-4 pt-3 text-sm text-muted-foreground">Nenhum prompt salvo ainda.</p>
      )}
      <p className="flex items-center justify-between gap-3 border-t border-border-soft px-3 text-xs text-subtle-foreground">
        <span className="hidden md:inline">{found.length ? "↑ ↓ para escolher, Enter para usar, Esc para fechar" : "Crie o primeiro nas Configurações"}</span>
        <Link to="/configuracoes#prompts" className="inline-flex min-h-11 items-center text-ice underline-offset-2 hover:underline md:min-h-9">
          Gerenciar prompts
        </Link>
      </p>
    </div>
  );
}
