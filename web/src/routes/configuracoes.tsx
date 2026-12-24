import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation } from "react-router";
import { toast } from "sonner";
import { PromptsEditor } from "@/components/prompts-editor";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { APP_STATE_KEY } from "@/hooks/use-app-state";
import { changeSettings, getSettings, type SettingItem, type SettingValue } from "@/lib/api";
import { cn } from "@/lib/utils";

const SETTINGS_KEY = ["settings"] as const;
const br = (value: number | string) => String(value).replace(".", ",");
const message = (error: unknown) => (error instanceof Error ? error.message : String(error));

function shown(item: SettingItem, value: SettingValue): string {
  if (typeof value === "boolean") return value ? "ligado" : "desligado";
  if (item.kind === "choice") return item.options.find((option) => option.value === value)?.label ?? String(value);
  return `${br(value)}${item.unit ? ` ${item.unit}` : ""}`;
}

/** Número: grava ao sair do campo ou com Enter. Valor recusado volta ao anterior, com o motivo embaixo. */
function NumberControl({ item, onSave, describedBy }: { item: SettingItem; onSave: (value: number) => void; describedBy: string }) {
  const [text, setText] = useState(String(item.value));
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setText(String(item.value)), [item.value]);
  const commit = () => {
    const value = Number(text.replace(",", "."));
    if (text.trim() === "" || Number.isNaN(value) || value < item.low || value > item.high || (item.kind === "int" && !Number.isInteger(value))) {
      setError(`Use ${item.kind === "int" ? "um número inteiro" : "um valor"} de ${br(item.low)} a ${br(item.high)}.`);
      return;
    }
    setError(null);
    if (value !== item.value) onSave(value);
  };
  return (
    <div className="flex flex-col items-start gap-1 md:items-end">
      <div className="flex items-center gap-2">
        <Input
          id={`set-${item.name}`}
          type="number"
          inputMode="decimal"
          min={item.low}
          max={item.high}
          step={item.step}
          value={text}
          aria-describedby={describedBy}
          aria-invalid={Boolean(error)}
          onChange={(e) => setText(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && commit()}
          className="min-h-11 w-24 text-right font-mono md:min-h-9"
        />
        {item.unit ? <span className="w-20 text-xs text-subtle-foreground">{item.unit}</span> : <span className="hidden w-20 md:block" />}
      </div>
      {error ? (
        <p role="alert" className="text-xs text-destructive-foreground">
          {error}
        </p>
      ) : null}
    </div>
  );
}

function SettingRow({ item, busy, onSave }: { item: SettingItem; busy: boolean; onSave: (value: SettingValue | null) => void }) {
  const id = `set-${item.name}`;
  const hint = `${id}-hint`;
  return (
    <li
      className={cn(
        "flex gap-2.5 border-b border-border-soft px-4 py-3.5 last:border-b-0 md:flex-row md:items-center md:gap-6",
        item.kind === "bool" ? "items-center gap-4" : "flex-col",
      )}
    >
      <div className="min-w-0 flex-1">
        <label htmlFor={id} className="text-sm text-foreground">
          {item.label}
        </label>
        <p id={hint} className="text-xs text-muted-foreground">
          {item.help} {item.when === "model" ? "Vale na próxima vez que o modelo ligar." : ""}
        </p>
        {item.changed ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => onSave(null)}
            aria-label={`Voltar ${item.label} para ${shown(item, item.default)}`}
            className="-mb-2 inline-flex min-h-11 items-center text-xs text-ice underline-offset-2 outline-none hover:underline focus-visible:underline md:mb-0 md:min-h-6"
          >
            Voltar para {shown(item, item.default)}
          </button>
        ) : null}
      </div>
      {item.kind === "bool" ? (
        <Switch id={id} checked={item.value === true} disabled={busy} aria-describedby={hint} onCheckedChange={onSave} />
      ) : item.kind === "choice" ? (
        <Select value={String(item.value)} disabled={busy} onValueChange={onSave}>
          <SelectTrigger id={id} aria-describedby={hint} className="w-full data-[size=default]:h-11 md:w-52 md:data-[size=default]:h-9">
            <SelectValue />
          </SelectTrigger>
          <SelectContent position="popper" align="end">
            {item.options.map((option) => (
              <SelectItem key={option.value} value={option.value} className="min-h-11 md:min-h-9">
                {option.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : (
        <NumberControl item={item} onSave={onSave} describedBy={hint} />
      )}
    </li>
  );
}

export default function Configuracoes() {
  const queryClient = useQueryClient();
  const { hash } = useLocation();
  const { data, isError, error } = useQuery({ queryKey: SETTINGS_KEY, queryFn: getSettings });
  const save = useMutation({
    mutationFn: ({ name, value }: { name: string; value: SettingValue | null }) => changeSettings({ [name]: value }),
    onSuccess: (result) => {
      queryClient.setQueryData(SETTINGS_KEY, result);
      void queryClient.invalidateQueries({ queryKey: APP_STATE_KEY });
      toast.success("Salvo.");
    },
    onError: (err) => {
      toast.error(`Falha ao salvar: ${message(err)}`);
      void queryClient.invalidateQueries({ queryKey: SETTINGS_KEY });
    },
  });
  const loaded = Boolean(data);
  useEffect(() => {
    if (hash && loaded) document.getElementById(hash.slice(1))?.scrollIntoView?.();
  }, [hash, loaded]);

  const groups = [...new Set(data?.items.map((item) => item.group))];
  return (
    <section className="mx-auto flex w-full max-w-4xl flex-col gap-6 p-4 md:p-6">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h1 className="text-xl font-semibold tracking-tight">Configurações</h1>
        <p className="min-w-0 text-xs text-subtle-foreground">cada mudança é salva na hora; chaves, pastas e endereços continuam no arquivo .env</p>
      </header>
      {isError ? <p className="text-sm text-destructive-foreground">Não foi possível carregar as configurações: {message(error)}</p> : null}
      {groups.map((group) => (
        <section key={group} aria-label={group} className="flex flex-col gap-2">
          <h2 className="text-[13px] text-muted-foreground">{group}</h2>
          <Card className="gap-0 overflow-hidden rounded-xl border-border-soft p-0 shadow-none">
            <ul>
              {data?.items
                .filter((item) => item.group === group)
                .map((item) => (
                  <SettingRow
                    key={item.name}
                    item={item}
                    busy={save.isPending && save.variables?.name === item.name}
                    onSave={(value) => save.mutate({ name: item.name, value })}
                  />
                ))}
            </ul>
          </Card>
        </section>
      ))}
      <PromptsEditor />
    </section>
  );
}
