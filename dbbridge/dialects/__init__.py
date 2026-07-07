"""Implementações por dialeto. Importar este pacote registra todos os dialetos disponíveis nos
registries de core/parser.py e core/renderer.py (via register_parser/register_renderer chamados no
import de cada módulo de dialeto). Dialetos "estrutura preparada" (mysql, sqlserver — Fases 2/5)
aparecem em `available_parsers()`/`available_renderers()` mas levantam `NotImplementedError` com
mensagem clara SE alguém tentar usá-los de verdade — nunca na importação."""
from . import mysql, postgres, sqlite, sqlserver  # noqa: F401 — o import já registra os dialetos
