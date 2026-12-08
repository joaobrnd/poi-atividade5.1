#!/usr/bin/env bash
# Roda a bateria completa: 3 aplicacoes x 5 configuracoes (base, h1, h2, v1, v2),
# uma de cada vez, e gera os graficos no final. Executar DENTRO da VM.
# Com ESCALA=1 cada experimento leva ~22 min (~5,5 h no total); use
#   ESCALA=0.5 ./scripts/06-rodar-todos.sh     para ~3 h.
# Dica: rode dentro de "tmux" ou "screen" para nao perder a execucao se o SSH cair.
set -uo pipefail
RAIZ=$(cd "$(dirname "$0")/.." && pwd)
APPS=${APPS:-"cpu memory io"}
POLITICAS=${POLITICAS:-"base h1 h2 v1 v2"}

mkdir -p "$RAIZ/resultados"
for app in $APPS; do
  for pol in $POLITICAS; do
    echo "################ $app / $pol  ($(date '+%H:%M:%S'))"
    "$RAIZ/scripts/05-executar-experimento.sh" "$app" "$pol" \
      2>&1 | tee "$RAIZ/resultados/log-$app-$pol.txt" || true
  done
done

python3 "$RAIZ/analise/gerar_graficos.py" "$RAIZ/resultados"
