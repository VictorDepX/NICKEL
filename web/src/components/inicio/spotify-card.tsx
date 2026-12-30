import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Music2Icon, PauseIcon, PlayIcon, SkipBackIcon, SkipForwardIcon, type LucideIcon } from "lucide-react";
import { toast } from "sonner";
import { CARD, CARD_LINK, CARD_TITLE, errorText } from "@/components/inicio/shared";
import { controlSpotify, getSpotify, type SpotifyAction, type SpotifyTrack } from "@/lib/api";
import { cn } from "@/lib/utils";

export const SPOTIFY_KEY = ["spotify"] as const;
const REFRESH_MS = 10_000;
const SETTLE_MS = 500; // o Spotify leva um instante para refletir o comando

export const trackTime = (ms: number) => {
  const total = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
};

/** Posição da faixa entre uma leitura e outra: conta sozinha enquanto toca. */
function useProgress(track: SpotifyTrack | null, readAt: number): number {
  const [now, setNow] = useState(() => Date.now());
  const playing = Boolean(track?.is_playing);
  useEffect(() => {
    if (!playing) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [playing, readAt]);
  if (!track) return 0;
  return Math.min(track.duration_ms, track.progress_ms + (playing ? Math.max(0, now - readAt) : 0));
}

function Control({ label, icon: Icon, main, disabled, onClick }: { label: string; icon: LucideIcon; main?: boolean; disabled: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "inline-flex size-11 items-center justify-center rounded-full focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-50",
        main ? "bg-primary text-primary-foreground hover:bg-primary/90" : "text-foreground hover:bg-muted",
      )}
    >
      <Icon aria-hidden="true" className="size-[18px] fill-current" />
    </button>
  );
}

/** Player do Spotify. Some quando a conta não está configurada; sem conexão, oferece conectar. */
export function SpotifyCard() {
  const queryClient = useQueryClient();
  const { data, dataUpdatedAt } = useQuery({ queryKey: SPOTIFY_KEY, queryFn: getSpotify, refetchInterval: REFRESH_MS });
  const track = data?.track ?? null;
  const progress = useProgress(track, dataUpdatedAt);
  const control = useMutation({
    mutationFn: async (action: SpotifyAction) => {
      await controlSpotify(action);
      await new Promise((resolve) => setTimeout(resolve, SETTLE_MS));
    },
    onError: (error) => toast.error(errorText(error)),
    onSettled: () => queryClient.invalidateQueries({ queryKey: SPOTIFY_KEY }),
  });

  if (!data || data.status === "disabled" || data.status === "needs_configuration") return null;
  if (data.status !== "ready") {
    return (
      <section className={CARD} aria-label="Spotify">
        <h2 className={CARD_TITLE}>Spotify</h2>
        <p className="text-sm text-muted-foreground">A conta não está conectada.</p>
        <a href={data.connect_url} className={cn(CARD_LINK, "mt-auto")}>
          Conectar Spotify
        </a>
      </section>
    );
  }

  const playing = Boolean(track?.is_playing);
  return (
    <section className={CARD} aria-label="Spotify">
      <div className="flex items-center gap-3.5">
        {track?.image ? (
          <img src={track.image} alt="" referrerPolicy="no-referrer" className="size-[76px] shrink-0 rounded-xl object-cover" />
        ) : (
          <span aria-hidden="true" className="flex size-[76px] shrink-0 items-center justify-center rounded-xl bg-secondary text-muted-foreground">
            <Music2Icon className="size-6" />
          </span>
        )}
        <div className="min-w-0">
          <h2 className={CARD_TITLE}>{track?.device ? `Spotify · ${track.device}` : "Spotify"}</h2>
          {track ? (
            <>
              <p className="mt-0.5 truncate text-base font-semibold">{track.name}</p>
              <p className="truncate text-[13px] text-muted-foreground">{track.artists}</p>
            </>
          ) : (
            <p className="mt-0.5 text-sm text-muted-foreground">{data.error ?? "Nada tocando."}</p>
          )}
        </div>
      </div>
      {track?.duration_ms ? (
        <div className="flex items-center gap-2.5 font-mono text-[11.5px] text-subtle-foreground">
          <span className="w-8">{trackTime(progress)}</span>
          <span aria-hidden="true" className="h-1 flex-1 overflow-hidden rounded-full bg-secondary">
            <span className="block h-full rounded-full bg-foreground" style={{ width: `${(progress / track.duration_ms) * 100}%` }} />
          </span>
          <span>{trackTime(track.duration_ms)}</span>
        </div>
      ) : null}
      <div className="mt-auto flex justify-center gap-2">
        <Control label="Faixa anterior" icon={SkipBackIcon} disabled={control.isPending || !track} onClick={() => control.mutate("previous")} />
        <Control
          main
          label={playing ? "Pausar" : "Tocar"}
          icon={playing ? PauseIcon : PlayIcon}
          disabled={control.isPending}
          onClick={() => control.mutate(playing ? "pause" : "play")}
        />
        <Control label="Próxima faixa" icon={SkipForwardIcon} disabled={control.isPending || !track} onClick={() => control.mutate("next")} />
      </div>
    </section>
  );
}
