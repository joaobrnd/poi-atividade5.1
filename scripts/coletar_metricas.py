#!/usr/bin/env python3
"""Coleta periodica de metricas do cluster durante um experimento.

Uso: coletar_metricas.py <app-label> <arquivo.csv> [intervalo_s]
  ex.: coletar_metricas.py cpu-service resultados/cpu/h1/cluster.csv 10

A cada intervalo grava uma linha com: pods, pods prontos, CPU e memoria
consumidas (metrics-server), requests/limits atuais dos pods, replicas
desejadas e metricas do HPA, recomendacao alvo do VPA, reinicios e nomes dos
pods (a troca de nome revela despejos/recriacoes pelo VPA). Para com Ctrl+C
ou SIGTERM. Usa apenas kubectl + biblioteca padrao do Python.
"""
import csv, json, signal, subprocess, sys, time

NS = "poi"
APP, SAIDA = sys.argv[1], sys.argv[2]
INTERVALO = float(sys.argv[3]) if len(sys.argv) > 3 else 10.0

SUF_MEM = {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40,
           "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}


def cpu_m(v):
    """'250m' -> 250 ; '1' -> 1000 ; '12345678n' -> 12.3 (milicores)."""
    if v in (None, ""):
        return None
    v = str(v)
    if v.endswith("n"):
        return float(v[:-1]) / 1e6
    if v.endswith("u"):
        return float(v[:-1]) / 1e3
    if v.endswith("m"):
        return float(v[:-1])
    return float(v) * 1000


def mem_mi(v):
    """'256Mi' -> 256 ; '262144Ki' -> 256 ; '268435456' -> 256 (MiB)."""
    if v in (None, ""):
        return None
    v = str(v)
    for suf in sorted(SUF_MEM, key=len, reverse=True):
        if v.endswith(suf):
            return float(v[: -len(suf)]) * SUF_MEM[suf] / 2**20
    return float(v) / 2**20


def kjson(*args):
    try:
        out = subprocess.run(["kubectl", *args, "-o", "json"], capture_output=True,
                             text=True, timeout=20)
        return json.loads(out.stdout) if out.returncode == 0 else {}
    except Exception:
        return {}


def raw(path):
    try:
        out = subprocess.run(["kubectl", "get", "--raw", path], capture_output=True,
                             text=True, timeout=20)
        return json.loads(out.stdout) if out.returncode == 0 else {}
    except Exception:
        return {}


def soma(vals):
    vals = [v for v in vals if v is not None]
    return round(sum(vals), 1) if vals else None


def amostra():
    sel = f"app={APP}"
    pods = kjson("get", "pods", "-n", NS, "-l", sel).get("items", [])
    pods = [p for p in pods if p["metadata"].get("deletionTimestamp") is None]
    prontos, req_c, req_m, lim_c, lim_m, restarts = 0, [], [], [], [], 0
    for p in pods:
        c = p["spec"]["containers"][0]
        # Com redimensionamento in-place, os recursos efetivos aparecem em
        # status.containerStatuses[].resources; senao, usa o spec.
        st = (p.get("status", {}).get("containerStatuses") or [{}])[0]
        res = st.get("resources") or c.get("resources", {})
        req_c.append(cpu_m(res.get("requests", {}).get("cpu")))
        req_m.append(mem_mi(res.get("requests", {}).get("memory")))
        lim_c.append(cpu_m(res.get("limits", {}).get("cpu")))
        lim_m.append(mem_mi(res.get("limits", {}).get("memory")))
        restarts += st.get("restartCount", 0)
        if any(cd["type"] == "Ready" and cd["status"] == "True"
               for cd in p.get("status", {}).get("conditions", [])):
            prontos += 1

    met = raw(f"/apis/metrics.k8s.io/v1beta1/namespaces/{NS}/pods?labelSelector=app%3D{APP}")
    uso_c = [cpu_m(i["containers"][0]["usage"]["cpu"]) for i in met.get("items", [])]
    uso_m = [mem_mi(i["containers"][0]["usage"]["memory"]) for i in met.get("items", [])]

    hpa_des = hpa_cpu = hpa_mem = None
    hpas = kjson("get", "hpa", "-n", NS, "-l", sel).get("items", [])
    if hpas:
        s = hpas[0].get("status", {})
        hpa_des = s.get("desiredReplicas")
        for m in s.get("currentMetrics") or []:
            r = m.get("resource", {})
            u = r.get("current", {}).get("averageUtilization")
            if r.get("name") == "cpu":
                hpa_cpu = u
            elif r.get("name") == "memory":
                hpa_mem = u

    vpa_c = vpa_m = vpa_cl = vpa_ml = vpa_cu = vpa_mu = None
    vpas = kjson("get", "vpa", "-n", NS, "-l", sel).get("items", [])
    if vpas:
        recs = vpas[0].get("status", {}).get("recommendation", {}).get("containerRecommendations", [])
        if recs:
            r = recs[0]
            vpa_c, vpa_m = cpu_m(r["target"].get("cpu")), mem_mi(r["target"].get("memory"))
            vpa_cl, vpa_ml = cpu_m(r.get("lowerBound", {}).get("cpu")), mem_mi(r.get("lowerBound", {}).get("memory"))
            vpa_cu, vpa_mu = cpu_m(r.get("upperBound", {}).get("cpu")), mem_mi(r.get("upperBound", {}).get("memory"))

    return {
        "ts": round(time.time(), 1),
        "pods": len(pods), "pods_prontos": prontos,
        "cpu_uso_m": soma(uso_c), "mem_uso_mi": soma(uso_m),
        "cpu_req_m": soma(req_c), "mem_req_mi": soma(req_m),
        "cpu_req_pod_m": req_c[0] if req_c else None, "mem_req_pod_mi": req_m[0] if req_m else None,
        "cpu_lim_pod_m": lim_c[0] if lim_c else None, "mem_lim_pod_mi": lim_m[0] if lim_m else None,
        "hpa_desejadas": hpa_des, "hpa_cpu_pct": hpa_cpu, "hpa_mem_pct": hpa_mem,
        "vpa_cpu_alvo_m": vpa_c, "vpa_mem_alvo_mi": vpa_m,
        "vpa_cpu_min_m": vpa_cl, "vpa_cpu_max_m": vpa_cu,
        "vpa_mem_min_mi": vpa_ml, "vpa_mem_max_mi": vpa_mu,
        "reinicios": restarts,
        "nomes_pods": " ".join(sorted(p["metadata"]["name"] for p in pods)),
    }


parar = False


def _sair(*_):
    global parar
    parar = True


signal.signal(signal.SIGTERM, _sair)
signal.signal(signal.SIGINT, _sair)

with open(SAIDA, "w", newline="") as f:
    w = None
    while not parar:
        t0 = time.time()
        linha = amostra()
        if w is None:
            w = csv.DictWriter(f, fieldnames=list(linha))
            w.writeheader()
        w.writerow(linha)
        f.flush()
        while not parar and time.time() - t0 < INTERVALO:
            time.sleep(0.5)
