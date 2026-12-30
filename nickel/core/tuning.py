"""Ajustes feitos pela tela Configurações, guardados em `data/ajustes.json` por cima do `.env`.

Só entram aqui opções seguras de mudar em uso. Segredos, endereços e pastas continuam no `.env`.
A instância de `Settings` é uma só para o NICKEL inteiro: mudar o valor nela vale na próxima leitura.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from nickel.config import Settings

log = logging.getLogger(__name__)
FILE_NAME = "ajustes.json"


class TuningError(ValueError):
    """Valor recusado, com o motivo pronto para a tela."""


@dataclass(frozen=True)
class Field:
    name: str  # atributo de `Settings`
    group: str
    label: str
    help: str
    kind: str  # "bool" | "int" | "float" | "choice"
    low: float = 0
    high: float = 0
    step: float = 1
    unit: str = ""
    options: tuple[tuple[str, str], ...] = ()
    when: str = "now"  # "now" | "model": só na próxima vez que o modelo ligar

    def check(self, value: Any) -> Any:
        if self.kind == "bool":
            if not isinstance(value, bool):
                raise TuningError(f"{self.label}: use ligado ou desligado.")
            return value
        if self.kind == "choice":
            if value not in {option for option, _ in self.options}:
                raise TuningError(f"{self.label}: opção desconhecida.")
            return value
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
            raise TuningError(f"{self.label}: escreva um número.")
        if not self.low <= value <= self.high:
            raise TuningError(f"{self.label}: use um valor de {self.low:g} a {self.high:g}.")
        if self.kind == "int":
            if int(value) != value:
                raise TuningError(f"{self.label}: use um número inteiro.")
            return int(value)
        return float(value)


VOICES = (
    ("pt-BR-AntonioNeural", "Antonio (Brasil)"),
    ("pt-BR-FranciscaNeural", "Francisca (Brasil)"),
    ("pt-BR-ThalitaMultilingualNeural", "Thalita (Brasil)"),
    ("pt-PT-DuarteNeural", "Duarte (Portugal)"),
    ("pt-PT-RaquelNeural", "Raquel (Portugal)"),
)
RATES = (("-20%", "Devagar"), ("+0%", "Normal"), ("+15%", "Rápida"), ("+30%", "Muito rápida"))

FIELDS: tuple[Field, ...] = (
    Field("llm_think", "Respostas", "Pensar por padrão", "Raciocina antes de responder: acerta mais em contas e planos, e demora mais.", "bool"),
    Field("llm_temperature", "Respostas", "Criatividade", "Baixa repete o caminho mais provável; alta varia mais e erra mais.", "float", 0, 1.5, 0.1),
    Field("llm_max_tokens", "Respostas", "Tamanho máximo da resposta", "Cerca de 1.500 palavras a cada 2.000 tokens.", "int", 256, 6144, 256, "tokens"),
    Field("agent_history_messages", "Respostas", "Mensagens lembradas na conversa", "Mais mensagens dão mais contexto e deixam a leitura mais lenta.", "int", 4, 40, 2, "mensagens"),
    Field("workspace_auto_route", "Respostas", "Escolher o workspace sozinho", "Usa o workspace que combina com cada pedido. Sem isto, fica no último que você escolheu.", "bool"),
    Field("web_search", "Respostas", "Pesquisar na internet", "Sem isto, ele responde só com o que sabe e com as suas notas.", "bool"),
    Field("llama_idle_minutes", "Modelo", "Desligar depois de parado", "Tempo sem uso até o modelo sair da memória. 0 = nunca.", "int", 0, 240, 5, "min", when="model"),
    Field("llama_min_free_gb", "Modelo", "RAM livre para ligar", "Com menos que isto, o modelo não liga, para o PC não travar.", "float", 0, 18, 0.5, "GB"),
    Field("llama_mtp", "Modelo", "Escrita acelerada (MTP)", "Escreve até 40% mais rápido, mas ocupa mais ~1 GB da placa e da RAM. Com outros programas abertos, pode reiniciar a placa.", "bool", when="model"),
    Field("llm_vision", "Modelo", "Aceitar fotos", "A primeira foto religa o modelo com a visão.", "bool", when="model"),
    Field("edge_tts_voice", "Voz", "Voz", "Quem fala as respostas no PC.", "choice", options=VOICES),
    Field("edge_tts_rate", "Voz", "Velocidade da fala", "", "choice", options=RATES),
    Field("voice_silence_seconds", "Voz", "Silêncio que encerra a gravação", "Quanto tempo calado até ele parar de ouvir.", "float", 0.5, 5, 0.5, "s"),
    Field("reminder_speak", "Voz", "Falar os lembretes", "Além do aviso na tela.", "bool"),
    Field("backup_keep", "Dados", "Cópias do banco guardadas", "Uma por dia. 0 = não faz cópia.", "int", 0, 60, 1, "cópias"),
    Field("audit_days", "Dados", "Histórico do Monitor", "O que passa disto some na limpeza diária. 0 = guarda tudo.", "int", 0, 365, 5, "dias"),
)
BY_NAME = {field.name: field for field in FIELDS}


def _path(settings: "Settings") -> Path:
    return settings.data_dir / FILE_NAME


def saved(settings: "Settings") -> dict[str, Any]:
    """Ajustes válidos do arquivo. Uma linha estragada não impede o NICKEL de subir."""
    try:
        raw = json.loads(_path(settings).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("Ignorei %s: %s", _path(settings), exc)
        return {}
    good: dict[str, Any] = {}
    for name, value in raw.items() if isinstance(raw, dict) else ():
        try:
            good[name] = BY_NAME[name].check(value)
        except (KeyError, TuningError) as exc:
            log.warning("Ajuste ignorado (%s): %s", name, exc)
    return good


def _put(settings: "Settings", name: str, value: Any) -> None:
    settings.env_values.setdefault(name, getattr(settings, name))  # o que o `.env` dizia, para o botão "Voltar"
    object.__setattr__(settings, name, value)


def apply(settings: "Settings") -> "Settings":
    """Põe os ajustes salvos por cima do `.env`, na própria instância."""
    for name, value in saved(settings).items():
        _put(settings, name, value)
    return settings


def change(settings: "Settings", changes: dict[str, Any]) -> list[Field]:
    """Muda e grava. `None` volta ao valor do `.env`. Tudo ou nada: um valor ruim não grava os outros."""
    checked: dict[str, Any] = {}
    for name, value in changes.items():
        if name not in BY_NAME:
            raise TuningError(f"Ajuste desconhecido: {name}.")
        checked[name] = None if value is None else BY_NAME[name].check(value)
    current = saved(settings)
    for name, value in checked.items():
        if value is None:
            current.pop(name, None)
        else:
            current[name] = value
    path = _path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(part, path)  # uma queda no meio não deixa o arquivo pela metade
    for name, value in checked.items():
        _put(settings, name, settings.env_values.get(name, getattr(settings, name)) if value is None else value)
    return [BY_NAME[name] for name in checked]


def describe(settings: "Settings") -> list[dict[str, Any]]:
    """Os ajustes para a tela, com o valor atual e o do `.env`."""
    mine = saved(settings)
    items = []
    for field in FIELDS:
        value = getattr(settings, field.name)
        options = field.options
        if field.kind == "choice" and value not in dict(options):
            options = ((value, value), *options)  # valor do `.env` fora da lista: aparece como está
        items.append(
            {
                "name": field.name, "group": field.group, "label": field.label, "help": field.help, "kind": field.kind,
                "low": field.low, "high": field.high, "step": field.step, "unit": field.unit,
                "options": [{"value": option, "label": label} for option, label in options],
                "when": field.when, "value": value, "changed": field.name in mine,
                "default": settings.env_values.get(field.name, value),
            }
        )  # fmt: skip
    return items
