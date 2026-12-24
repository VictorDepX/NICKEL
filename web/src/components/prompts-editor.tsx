import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PencilIcon, Trash2Icon } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { PROMPTS_KEY } from "@/hooks/use-shell-data";
import { ApiError, createPrompt, deletePrompt, getPrompts, updatePrompt, type SavedPrompt } from "@/lib/api";

const message = (error: unknown) => (error instanceof Error ? error.message : String(error));

function PromptForm({ start, onDone }: { start: SavedPrompt | null; onDone: () => void }) {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState(start?.title ?? "");
  const [text, setText] = useState(start?.text ?? "");
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => (start ? updatePrompt(start.id, { title, text }) : createPrompt({ title, text })),
    onSuccess: () => {
      toast.success(start ? "Prompt salvo." : "Prompt criado.");
      void queryClient.invalidateQueries({ queryKey: PROMPTS_KEY });
      onDone();
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 422) setError(err.message);
      else toast.error(`Falha ao salvar o prompt: ${message(err)}`);
    },
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    save.mutate();
  };
  return (
    <form onSubmit={submit} noValidate aria-label={start ? "Editar prompt" : "Novo prompt"} className="flex flex-col gap-3 border-b border-border-soft p-4 last:border-b-0">
      <div className="flex flex-col gap-1.5">
        <label htmlFor="prompt-title" className="text-[13px] text-muted-foreground">
          Nome
        </label>
        <Input id="prompt-title" autoFocus value={title} maxLength={80} onChange={(e) => setTitle(e.target.value)} className="min-h-11 md:min-h-10" />
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor="prompt-text" className="text-[13px] text-muted-foreground">
          Texto
        </label>
        <Textarea id="prompt-text" value={text} maxLength={4000} rows={4} onChange={(e) => setText(e.target.value)} aria-describedby="prompt-hint" />
        <p id="prompt-hint" className="text-xs text-subtle-foreground">
          Um trecho entre colchetes, como [assunto], já vem selecionado para você trocar.
        </p>
      </div>
      {error ? (
        <p role="alert" className="text-xs text-destructive-foreground">
          {error}
        </p>
      ) : null}
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending} className="min-h-11 rounded-[10px] px-5 md:min-h-10">
          {start ? "Salvar" : "Criar prompt"}
        </Button>
        <Button type="button" variant="ghost" onClick={onDone} className="min-h-11 md:min-h-10">
          Cancelar
        </Button>
      </div>
    </form>
  );
}

export function PromptsEditor() {
  const queryClient = useQueryClient();
  const { data: prompts, isError } = useQuery({ queryKey: PROMPTS_KEY, queryFn: getPrompts });
  const [form, setForm] = useState<number | "novo" | null>(null);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: PROMPTS_KEY });
  const remove = useMutation({
    mutationFn: (prompt: SavedPrompt) => deletePrompt(prompt.id),
    onSuccess: (_result, prompt) =>
      toast.success("Prompt apagado.", {
        action: { label: "Desfazer", onClick: () => void createPrompt(prompt).then(refresh, (err) => toast.error(`Falha ao recriar: ${message(err)}`)) },
      }),
    onError: (err) => toast.error(`Falha ao apagar: ${message(err)}`),
    onSettled: refresh,
  });

  return (
    <section id="prompts" aria-labelledby="prompts-h" className="flex scroll-mt-4 flex-col gap-2">
      <div className="flex items-center gap-3">
        <h2 id="prompts-h" className="flex-1 text-[13px] text-muted-foreground">
          Prompts salvos
        </h2>
        <Button variant="outline" size="sm" onClick={() => setForm("novo")} className="min-h-11 rounded-[10px] md:min-h-9">
          Novo prompt
        </Button>
      </div>
      <Card className="gap-0 overflow-hidden rounded-xl border-border-soft p-0 shadow-none">
        {form === "novo" ? <PromptForm start={null} onDone={() => setForm(null)} /> : null}
        {isError ? <p className="p-4 text-sm text-destructive-foreground">Não foi possível carregar os prompts.</p> : null}
        {prompts?.length ? (
          <ul aria-label="Prompts salvos">
            {prompts.map((prompt) =>
              form === prompt.id ? (
                <li key={prompt.id}>
                  <PromptForm start={prompt} onDone={() => setForm(null)} />
                </li>
              ) : (
                <li key={prompt.id} className="flex items-center gap-3 border-b border-border-soft px-4 py-3 last:border-b-0">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm text-foreground">{prompt.title}</p>
                    <p className="line-clamp-2 text-xs text-muted-foreground">{prompt.text}</p>
                  </div>
                  <Button variant="ghost" size="icon" aria-label={`Editar ${prompt.title}`} title="Editar" onClick={() => setForm(prompt.id)} className="size-11 text-muted-foreground md:size-9">
                    <PencilIcon aria-hidden="true" />
                  </Button>
                  <Button variant="ghost" size="icon" aria-label={`Apagar ${prompt.title}`} title="Apagar" disabled={remove.isPending} onClick={() => remove.mutate(prompt)} className="size-11 text-muted-foreground md:size-9">
                    <Trash2Icon aria-hidden="true" />
                  </Button>
                </li>
              ),
            )}
          </ul>
        ) : prompts && form !== "novo" ? (
          <p className="p-4 text-sm text-muted-foreground">Nenhum ainda. Salve um pedido que você repete e use-o digitando / na conversa.</p>
        ) : null}
      </Card>
    </section>
  );
}
