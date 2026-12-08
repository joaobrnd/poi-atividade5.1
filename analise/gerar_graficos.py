#!/usr/bin/env python3
"""Gera graficos e tabelas comparativas a partir de resultados/<app>/<politica>/.

Uso: python3 analise/gerar_graficos.py [pasta_resultados]
Requer: pandas, matplotlib  (pip install pandas matplotlib)

Saidas em resultados/graficos/ :
  <app>-linha-do-tempo.png   vazao, p95, replicas, CPU e memoria x tempo, por politica
  <app>-vpa-recursos.png     requests aplicados x uso x alvo do VPA (V1 e V2)
  <app>-comparativo.png      barras por fase de carga (p95, erros, pods, CPU alocada)
  resumo.csv / resumo.md     tabela app x politica x fase
"""
import json, sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

RAIZ = Path(sys.argv[1] if len(sys.argv) > 1 else "resultados")
SAIDA = RAIZ / "graficos"
SAIDA.mkdir(parents=True, exist_ok=True)

POLITICAS = ["base", "h1", "h2", "v1", "v2"]
NOMES = {"base": "Sem autoscaling", "h1": "HPA H1 conservadora", "h2": "HPA H2 agressiva",
         "v1": "VPA V1 Recreate", "v2": "VPA V2 InPlace"}
# Cinza neutro para a referencia; demais em ordem fixa da paleta categorica.
CORES = {"base": "#8a8a8a", "h1": "#257de0", "h2": "#f47230", "v1": "#00b894", "v2": "#ee7fac"}
ESTILO = {"base": ":", "h1": "-", "h2": "-", "v1": "--", "v2": "--"}
TINTA, TINTA2, GRADE = "#1f1f1f", "#6b6b6b", "#e6e6e6"

# Fases do perfil "niveis" (segundos, antes da ESCALA) - igual a loadtest/carga.js
ESTAGIOS = [60, 180, 60, 240, 60, 300, 30, 240]
FASES = [("Baixo", 1), ("Medio", 3), ("Alto", 5), ("Baixo (volta)", 7)]

plt.rcParams.update({
    "font.size": 9, "axes.edgecolor": GRADE, "axes.labelcolor": TINTA2,
    "xtick.color": TINTA2, "ytick.color": TINTA2, "axes.grid": True,
    "grid.color": GRADE, "grid.linewidth": 0.6, "axes.spines.top": False,
    "axes.spines.right": False, "axes.titlesize": 10, "axes.titlecolor": TINTA,
    "legend.frameon": False, "figure.dpi": 130,
})


def janelas(escala):
    """[(nome, ini_s, fim_s)] de cada fase estavel."""
    t, lim = 0, []
    for d in ESTAGIOS:
        lim.append((t, t + d * escala))
        t += d * escala
    return [(n, *lim[i]) for n, i in FASES]


def ler_k6(pasta, inicio):
    arq = pasta / "k6.csv.gz"
    if not arq.exists():
        arq = pasta / "k6.csv"
    if not arq.exists():
        return None
    df = pd.read_csv(arq, usecols=lambda c: c in {
        "metric_name", "timestamp", "metric_value", "status", "extra_tags", "op"}, low_memory=False)
    df = df[df.metric_name.isin(["http_req_duration", "http_reqs", "http_req_failed",
                                  "iterations", "dropped_iterations"])].copy()
    df["t"] = df.timestamp - inicio
    if "op" not in df.columns:
        df["op"] = df.get("extra_tags", pd.Series(dtype=str)).astype(str) \
            .str.extract(r"op=([^&]+)", expand=False)
    return df


def series_k6(k6, passo=10):
    """Agrega o k6 em janelas de `passo` s: vazao, p50, p95, erro%."""
    k6 = k6.copy()
    k6["bin"] = (k6.t // passo) * passo
    dur = k6[k6.metric_name == "http_req_duration"].groupby("bin").metric_value
    reqs = k6[k6.metric_name == "http_reqs"].groupby("bin").metric_value.sum() / passo
    falha = k6[k6.metric_name == "http_req_failed"].groupby("bin").metric_value.mean() * 100
    return pd.DataFrame({"rps": reqs, "p50": dur.median(), "p95": dur.quantile(0.95),
                         "erro_pct": falha}).reset_index().rename(columns={"bin": "t"})


def carregar(app_dir):
    runs = {}
    for pol in POLITICAS:
        p = app_dir / pol
        if not (p / "meta.json").exists():
            continue
        meta = json.loads((p / "meta.json").read_text())
        cl = pd.read_csv(p / "cluster.csv") if (p / "cluster.csv").exists() else pd.DataFrame()
        if not cl.empty:
            cl["t"] = cl.ts - meta["inicio"]
        k6 = ler_k6(p, meta["inicio"])
        runs[pol] = dict(meta=meta, cl=cl, k6=k6, ts=series_k6(k6) if k6 is not None else None)
    return runs


def sombrear_fases(ax, escala, rotulos=False):
    for i, (nome, a, b) in enumerate(janelas(escala)):
        ax.axvspan(a / 60, b / 60, color="#f3f3f3" if i % 2 else "#fafafa", zorder=0, lw=0)
        if rotulos:
            ax.text((a + b) / 120, 1.02, nome, transform=ax.get_xaxis_transform(),
                    ha="center", va="bottom", fontsize=8, color=TINTA2)


def linha_do_tempo(app, runs):
    paineis = [
        ("Vazao (req/s)", lambda r: (r["ts"], "rps")),
        ("Tempo de resposta p95 (ms)", lambda r: (r["ts"], "p95")),
        ("Pods prontos", lambda r: (r["cl"], "pods_prontos")),
        ("Taxa de erro (%)", lambda r: (r["ts"], "erro_pct")),
        ("CPU consumida - soma dos pods (milicores)", lambda r: (r["cl"], "cpu_uso_m")),
        ("Memoria consumida - soma dos pods (MiB)", lambda r: (r["cl"], "mem_uso_mi")),
    ]
    fig, axs = plt.subplots(3, 2, figsize=(12, 9.5), sharex=True)
    escala = next(iter(runs.values()))["meta"].get("escala", 1)
    for ax, (tit, f) in zip(axs.flat, paineis):
        sombrear_fases(ax, escala, rotulos=ax in axs[0])
        for pol, r in runs.items():
            df, col = f(r)
            if df is None or df.empty or col not in df:
                continue
            ax.plot(df.t / 60, df[col], color=CORES[pol], ls=ESTILO[pol], lw=1.6,
                    label=NOMES[pol], drawstyle="steps-post" if col == "pods_prontos" else "default")
        ax.set_title(tit, loc="left", pad=16 if ax in axs[0] else 6)
        ax.set_ylim(bottom=0)
    for ax in axs[-1]:
        ax.set_xlabel("tempo desde o inicio da carga (min)")
    h, l = axs[0][0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=5, bbox_to_anchor=(0.5, -0.005))
    fig.suptitle(f"{app}-service: comportamento sob niveis de carga Baixo -> Medio -> Alto -> Baixo",
                 x=0.01, ha="left", color=TINTA, fontsize=12)
    fig.tight_layout(rect=(0, 0.03, 1, 0.97))
    fig.savefig(SAIDA / f"{app}-linha-do-tempo.png", bbox_inches="tight")
    plt.close(fig)


def vpa_recursos(app, runs):
    vp = [p for p in ("v1", "v2") if p in runs and not runs[p]["cl"].empty]
    if not vp:
        return
    fig, axs = plt.subplots(len(vp), 2, figsize=(12, 3.6 * len(vp)), squeeze=False, sharex=True)
    for linha, pol in zip(axs, vp):
        cl, esc = runs[pol]["cl"], runs[pol]["meta"].get("escala", 1)
        for ax, (uso, req, lim, alvo, unid) in zip(linha, [
                ("cpu_uso_m", "cpu_req_pod_m", "cpu_lim_pod_m", "vpa_cpu_alvo_m", "milicores"),
                ("mem_uso_mi", "mem_req_pod_mi", "mem_lim_pod_mi", "vpa_mem_alvo_mi", "MiB")]):
            sombrear_fases(ax, esc, rotulos=ax in axs[0])
            pods = cl.pods.where(cl.pods > 0)
            ax.plot(cl.t / 60, cl[uso] / pods, color=TINTA, lw=1.4, label="uso medio por pod")
            ax.plot(cl.t / 60, cl[req], color=CORES[pol], lw=2, drawstyle="steps-post",
                    label="request aplicado ao pod")
            ax.plot(cl.t / 60, cl[lim], color=CORES[pol], lw=1, ls=":", drawstyle="steps-post",
                    label="limit do pod")
            ax.plot(cl.t / 60, cl[alvo], color=TINTA2, lw=1.2, ls="--", label="alvo recomendado pelo VPA")
            # troca de nome dos pods = pod despejado e recriado pelo VPA
            nomes = cl.nomes_pods.fillna("")
            trocas = cl.t[(nomes != nomes.shift()) & (nomes.shift().notna()) & (cl.index > 0)]
            for t in trocas:
                ax.axvline(t / 60, color="#ec4647", lw=0.8, alpha=0.6)
            ax.set_title(f"{NOMES[pol]} - {'CPU' if 'cpu' in uso else 'Memoria'} ({unid})",
                         loc="left", pad=16 if ax in axs[0] else 6)
            ax.set_ylim(bottom=0)
    for ax in axs[-1]:
        ax.set_xlabel("tempo desde o inicio da carga (min)")
    h, l = axs[0][0].get_legend_handles_labels()
    h.append(plt.Line2D([], [], color="#ec4647", lw=0.8)); l.append("pod recriado")
    fig.legend(h, l, loc="lower center", ncol=5, bbox_to_anchor=(0.5, -0.01))
    fig.suptitle(f"{app}-service: ajuste vertical de recursos pelo VPA", x=0.01, ha="left",
                 color=TINTA, fontsize=12)
    fig.tight_layout(rect=(0, 0.04, 1, 0.97))
    fig.savefig(SAIDA / f"{app}-vpa-recursos.png", bbox_inches="tight")
    plt.close(fig)


def resumo(app, runs):
    linhas = []
    for pol, r in runs.items():
        esc = r["meta"].get("escala", 1)
        for nome, a, b in janelas(esc):
            lin = {"app": app, "politica": pol, "fase": nome}
            if r["k6"] is not None:
                k = r["k6"][(r["k6"].t >= a) & (r["k6"].t < b)]
                d = k[k.metric_name == "http_req_duration"].metric_value
                lin.update(
                    vazao_rps=round(k[k.metric_name == "http_reqs"].metric_value.sum() / (b - a), 2),
                    p50_ms=round(d.median(), 1) if len(d) else None,
                    p95_ms=round(d.quantile(.95), 1) if len(d) else None,
                    p99_ms=round(d.quantile(.99), 1) if len(d) else None,
                    erro_pct=round(k[k.metric_name == "http_req_failed"].metric_value.mean() * 100, 2)
                    if (k.metric_name == "http_req_failed").any() else None,
                    descartadas=int(k[k.metric_name == "dropped_iterations"].metric_value.sum()))
            c = r["cl"]
            if not c.empty:
                c = c[(c.t >= a) & (c.t < b)]
                lin.update(
                    pods_medio=round(c.pods_prontos.mean(), 2), pods_max=int(c.pods.max()),
                    cpu_uso_m=round(c.cpu_uso_m.mean(), 0), cpu_req_m=round(c.cpu_req_m.mean(), 0),
                    mem_uso_mi=round(c.mem_uso_mi.mean(), 0), mem_req_mi=round(c.mem_req_mi.mean(), 0),
                    efic_cpu_pct=round(100 * c.cpu_uso_m.mean() / c.cpu_req_m.mean(), 1)
                    if c.cpu_req_m.mean() else None,
                    reinicios=int(c.reinicios.max() - c.reinicios.min()))
            linhas.append(lin)
    return pd.DataFrame(linhas)


def comparativo(app, df):
    if df.empty or "p95_ms" not in df:
        return
    metricas = [("p95_ms", "Tempo de resposta p95 (ms)"), ("erro_pct", "Taxa de erro (%)"),
                ("pods_medio", "Pods prontos (media)"),
                ("cpu_req_m", "CPU alocada - requests somados (milicores)")]
    fases = [f for f, _ in FASES]
    pols = [p for p in POLITICAS if p in df.politica.unique()]
    fig, axs = plt.subplots(2, 2, figsize=(12, 7.5))
    larg = 0.8 / len(pols)
    for ax, (col, tit) in zip(axs.flat, metricas):
        if col not in df:
            ax.set_visible(False)
            continue
        for i, pol in enumerate(pols):
            s = df[df.politica == pol].set_index("fase").reindex(fases)[col]
            xs = [j + (i - (len(pols) - 1) / 2) * larg for j in range(len(fases))]
            ax.bar(xs, s.fillna(0), width=larg * 0.88, color=CORES[pol], label=NOMES[pol])
        ax.set_xticks(range(len(fases)), fases)
        ax.set_title(tit, loc="left")
        ax.grid(axis="x", visible=False)
    h, l = axs[0][0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=5, bbox_to_anchor=(0.5, -0.01))
    fig.suptitle(f"{app}-service: comparacao entre politicas por nivel de carga", x=0.01,
                 ha="left", color=TINTA, fontsize=12)
    fig.tight_layout(rect=(0, 0.04, 1, 0.97))
    fig.savefig(SAIDA / f"{app}-comparativo.png", bbox_inches="tight")
    plt.close(fig)


tabelas = []
for app in ["cpu", "memory", "io"]:
    if not (RAIZ / app).is_dir():
        continue
    runs = carregar(RAIZ / app)
    if not runs:
        continue
    print(f"{app}: politicas encontradas = {list(runs)}")
    linha_do_tempo(app, runs)
    vpa_recursos(app, runs)
    df = resumo(app, runs)
    comparativo(app, df)
    tabelas.append(df)

if tabelas:
    tudo = pd.concat(tabelas, ignore_index=True)
    tudo.to_csv(SAIDA / "resumo.csv", index=False)
    with open(SAIDA / "resumo.md", "w") as f:
        for app, g in tudo.groupby("app", sort=False):
            f.write(f"\n### {app}-service\n\n")
            try:
                f.write(g.drop(columns="app").to_markdown(index=False))
            except ImportError:  # pacote tabulate ausente
                f.write("```\n" + g.drop(columns="app").to_string(index=False) + "\n```")
            f.write("\n")
    print(f"graficos e tabelas em {SAIDA}")
else:
    print("nenhum resultado encontrado em", RAIZ)
