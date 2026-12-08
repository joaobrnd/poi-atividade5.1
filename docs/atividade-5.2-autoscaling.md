# Atividade 5.2 — Provisionamento automático com HPA e VPA (Grupo 15)

Continuação da [atividade 5.1](../README.md). Sobre o mesmo cluster (Minikube
v1.39, Kubernetes v1.37, 1 nó com 3 vCPU / 6 GB na VM `vm-k8s-grupo-15`) foram
instalados o **Metrics Server** e o **Vertical Pod Autoscaler**, definidas duas
políticas de HPA e duas de VPA para cada uma das três aplicações e executados
testes de carga com o **k6** em níveis crescentes de demanda.

> Seções marcadas com **[PREENCHER]** devem ser completadas com os resultados
> obtidos na execução (tabelas em `resultados/graficos/resumo.md`).

## 1. Componentes instalados

Script: [`scripts/04-instalar-autoscalers.sh`](../scripts/04-instalar-autoscalers.sh)

| Componente | Versão | Função |
|---|---|---|
| Metrics Server | addon do Minikube | Coleta CPU/memória dos pods periodicamente (resolução de 15–60 s) e serve a API `metrics.k8s.io`, usada pelo HPA e pelo VPA |
| HPA | nativo (`autoscaling/v2`) | Controlador do `kube-controller-manager`; ajusta `replicas` a cada 15 s |
| VPA recommender | 1.8.1 | Monta histogramas de consumo e calcula `target`, `lowerBound` e `upperBound` |
| VPA updater | 1.8.1 | Despeja (ou redimensiona in-place) pods cujos requests estão fora da faixa recomendada |
| VPA admission-controller | 1.8.1 | Webhook que reescreve os requests dos pods no momento da criação |

O HPA já faz parte do Kubernetes; ele só precisa de uma fonte de métricas, que é o
Metrics Server. O VPA não vem com o Kubernetes: é instalado a partir do
repositório `kubernetes/autoscaler` pelo script oficial `hack/vpa-up.sh`. A
versão 1.8.x foi escolhida porque é a que suporta Kubernetes 1.36–1.38.

Verificação:

```
kubectl get pods -n kube-system | grep -E 'metrics-server|vpa-'
kubectl top pods -n poi
kubectl api-resources | grep verticalpodautoscaler
```

## 2. Políticas de provisionamento

Manifestos: [`k8s/autoscaling/hpa/`](../k8s/autoscaling/hpa) e
[`k8s/autoscaling/vpa/`](../k8s/autoscaling/vpa)

### 2.1 HPA

A utilização (%) é medida em relação ao **request** do container (CPU 250m em
todas; memória 256Mi no cpu/io e 512Mi no memory-service).

| App | Política | Métrica(s) e alvo | min–max | Subida | Descida |
|---|---|---|---|---|---|
| cpu | **H1 conservadora** | CPU 70% | 1–4 | +1 pod/60 s, janela 60 s | −1 pod/60 s, janela 300 s |
| cpu | **H2 agressiva** | CPU 40% | 1–6 | +100% ou +4 pods/15 s, sem janela | −50%/30 s, janela 60 s |
| memory | H1 conservadora | Memória 75% | 1–3 | idem H1 | idem H1 |
| memory | H2 agressiva | CPU 50% **e** memória 60% | 1–3 | idem H2 | idem H2 |
| io | H1 conservadora | CPU 70% | 1–3 | idem H1 | idem H1 |
| io | H2 agressiva | CPU 40% **e** memória 70% | 1–3 | idem H2 | idem H2 |

Justificativas:

- **Alvo de utilização.** H1 deixa os pods trabalharem perto da saturação (menos
  réplicas, mais risco de latência alta durante a subida). H2 mantém folga
  grande (mais réplicas, mais recurso alocado, latência menor).
- **`behavior`.** H1 imita o comportamento padrão, com subida em passos de 1
  pod e a janela de estabilização de 5 min na descida, que evita oscilação. H2
  reage em 15 s e devolve recursos em 1 min — testamos se isso compensa ou gera
  *flapping*.
- **Máximo de réplicas** limitado pela capacidade do nó (3 vCPU, 6 GB): 6 × 250m
  de CPU no cpu-service; 3 réplicas para memory (cada uma aloca o buffer de até
  1 GB) e io (cada réplica do StatefulSet cria um PVC próprio).
- **memory-service com memória como métrica.** O buffer residente não diminui
  quando a carga cai; por isso a expectativa é que o HPA escale para cima mas
  **não consiga descer** — é um dos efeitos que o experimento deve mostrar. Na
  H2 a CPU também entra, e o HPA usa a métrica que pedir mais réplicas.
- **Ressalvas de arquitetura (da atividade 5.1).** Escalar horizontalmente o
  memory-service multiplica o buffer e torna `/cache/status` inconsistente entre
  pods; escalar o io-service cria volumes independentes, então um documento
  gravado num pod não é encontrado se a leitura cair em outro (aparece como erro
  404 na operação `read`). Testamos mesmo assim, porque o enunciado pede duas
  políticas por aplicação, e registramos o efeito na análise.

### 2.2 VPA

| App | Política | updateMode | Valores controlados | minAllowed | maxAllowed |
|---|---|---|---|---|---|
| cpu, io | **V1 Recreate** | `Recreate` | requests **e** limits (mantém a proporção) | 100m / 128Mi | 1500m / 1Gi |
| cpu, io | **V2 InPlace** | `InPlaceOrRecreate` | só requests (limits fixos) | 50m / 64Mi | 1 CPU / 512Mi |
| memory | V1 Recreate | `Recreate` | requests e limits | 100m / 512Mi | 1500m / 2Gi |
| memory | V2 InPlace | `InPlaceOrRecreate` | só requests | 50m / 256Mi | 1 CPU / 1536Mi |

- **Recreate × InPlaceOrRecreate.** No V1 cada mudança de recurso é aplicada
  despejando o pod e recriando-o; com 1 réplica isso derruba o serviço por alguns
  segundos (aparece como erros no k6). No V2 o kubelet redimensiona o container
  sem reiniciá-lo (o feature gate `InPlacePodVerticalScaling` já vem ativo no
  Kubernetes 1.37) e só recria o pod se não for possível.
- **RequestsAndLimits × RequestsOnly.** No V1 o limit acompanha o request (o
  pod pode crescer de fato); no V2 o limit continua o original, então o VPA só
  melhora o escalonamento/garantia de recursos, sem aumentar o teto.
- **`minReplicas: 1`.** Por padrão o updater só age quando há ≥ 2 réplicas;
  memory-service e io-service têm 1.
- **minAllowed de memória do memory-service (512Mi no V1).** Com
  RequestsAndLimits o limit é request × 3; um request abaixo de 512Mi baixaria o
  limit para menos que o buffer de 1 GB e causaria OOMKill.
- **HPA e VPA nunca rodam juntos** no mesmo workload: ambos reagem a
  CPU/memória e um desfaria o efeito do outro. Cada experimento começa do estado
  base, sem nenhum autoscaler.

## 3. Metodologia dos testes de carga

### 3.1 Ferramentas e ambiente

- **Gerador de carga:** k6 (`loadtest/carga.js`), executado **na própria VM**
  contra os NodePorts (`localhost:3000x`). Isso elimina a variação do Load
  Balancer compartilhado pela turma e da rede externa. Custo: o k6 divide a VM
  com o cluster — por isso o Minikube usa 3 das 4 vCPUs, deixando 1 livre para o
  k6 e o sistema.
- **Coleta do cluster:** `scripts/coletar_metricas.py`, a cada 10 s: pods
  prontos, CPU e memória consumidas (metrics-server), requests/limits efetivos,
  réplicas desejadas e utilização vistas pelo HPA, alvo e faixa do VPA, reinícios
  e nomes dos pods (troca de nome = pod recriado).
- **Coleta da aplicação:** saída CSV do k6 com cada requisição (tempo de
  resposta, status, operação).

### 3.2 Carga e níveis de demanda

O k6 usa **taxa de chegada controlada** (`ramping-arrival-rate`): a demanda é
definida em requisições por segundo e não depende da velocidade do servidor —
se a aplicação satura, as requisições se acumulam e a latência sobe, em vez de
o cliente simplesmente desacelerar.

| Fase | Duração | Demanda |
|---|---|---|
| Rampa + **Baixo** | 1 + 3 min | ~20% da capacidade de 1 pod |
| Rampa + **Médio** | 1 + 4 min | ~60% da capacidade de 1 pod |
| Rampa + **Alto** | 1 + 5 min | ~150% da capacidade de 1 pod (força o escalonamento) |
| **Baixo (volta)** | 0,5 + 4 min | volta ao nível baixo: observa a redução |

A capacidade de 1 pod foi medida numa **calibração** (rampa linear de 1 até
`RPS_MAX` em 10 min, sem autoscaling): é a taxa em que o p95 dispara ou surgem
erros. Níveis usados (`loadtest/niveis.env`): **[PREENCHER]**

| App | Operação testada | Capacidade de 1 pod | Baixo | Médio | Alto |
|---|---|---|---|---|---|
| cpu | `GET /recommend` | — req/s | — | — | — |
| memory | `GET /cache/status` | — | — | — | — |
| io | `POST` + `GET` + `DELETE /documents` | — | — | — | — |

### 3.3 Cenários

3 aplicações × 5 configurações = **15 experimentos**, executados um de cada vez
(`scripts/06-rodar-todos.sh`):

| Configuração | Descrição |
|---|---|
| `base` | manifesto original da 5.1, sem autoscaler (referência) |
| `h1`, `h2` | HPA conservadora e agressiva |
| `v1`, `v2` | VPA Recreate e InPlaceOrRecreate |

Antes de cada experimento o script remove HPA/VPA, reaplica o manifesto
original, faz `rollout restart` e espera 60 s, para que todos partam do mesmo
estado.

### 3.4 Métricas comparadas

| Métrica | Fonte | Leitura |
|---|---|---|
| Tempo de resposta p50/p95/p99 | k6 | experiência do usuário |
| Vazão (req/s atendidas) | k6 | se acompanhou a demanda |
| Taxa de erro / iterações descartadas | k6 | saturação, despejos do VPA, 404 do io |
| Réplicas prontas | kubectl | ação do HPA |
| CPU e memória consumidas | metrics-server | uso real |
| CPU e memória **alocadas** (soma dos requests) | spec/status dos pods | custo — o que o cluster reserva |
| Eficiência = uso / alocado | derivada | desperdício de recursos |
| Reinícios / pods recriados | kubectl | disrupção causada pelo VPA |

## 4. Resultados **[PREENCHER]**

Gerados por `python3 analise/gerar_graficos.py resultados` em
`resultados/graficos/`. Para cada aplicação:

### 4.1 cpu-service

![linha do tempo](../resultados/graficos/cpu-linha-do-tempo.png)
![comparativo](../resultados/graficos/cpu-comparativo.png)
![VPA](../resultados/graficos/cpu-vpa-recursos.png)

Tabela: colar a seção `cpu-service` de `resultados/graficos/resumo.md`.

### 4.2 memory-service

![linha do tempo](../resultados/graficos/memory-linha-do-tempo.png)
![comparativo](../resultados/graficos/memory-comparativo.png)
![VPA](../resultados/graficos/memory-vpa-recursos.png)

### 4.3 io-service

![linha do tempo](../resultados/graficos/io-linha-do-tempo.png)
![comparativo](../resultados/graficos/io-comparativo.png)
![VPA](../resultados/graficos/io-vpa-recursos.png)

## 5. Análise comparativa **[PREENCHER]**

Roteiro de perguntas para cada aplicação (responder com os números da tabela):

1. **Sem autoscaling:** em que nível a aplicação saturou (p95, erros)? Esse é o
   problema que os autoscalers deveriam resolver.
2. **H1 × H2:** quanto tempo cada uma levou para atingir o número final de
   réplicas na fase Alta? Qual foi o pico de p95 durante a subida? Quantas
   réplicas/CPU alocada a mais a H2 usou para isso? A H2 oscilou?
3. **Descida:** na fase "Baixo (volta)", em quanto tempo cada política devolveu
   réplicas? (H1 deve esperar ~5 min pela janela de estabilização.)
4. **V1 × V2:** quantas vezes o pod foi recriado no V1 e qual o efeito em erros?
   O V2 conseguiu redimensionar sem reinício? O alvo recomendado acompanhou a
   carga, e com que atraso?
5. **HPA × VPA:** qual mecanismo atendeu melhor a fase Alta com 1 nó de 3 vCPU?
   (Com VPA, o teto é o maxAllowed de um pod; com HPA, a soma das réplicas.) Qual
   teve melhor eficiência uso/alocado?
6. **Por aplicação:** o tipo de carga (CPU, memória residente, disco com
   estado) favorece qual mecanismo? Esperado: cpu-service → HPA; memory-service →
   VPA (escalar horizontalmente duplica o buffer e o HPA por memória não desce);
   io-service → VPA (réplicas com volumes separados quebram a leitura por ID).

## 6. Conclusões **[PREENCHER]**

## 7. Como reproduzir

```
# na VM, dentro do repositório
./scripts/04-instalar-autoscalers.sh
./scripts/descobrir-endpoints.sh            # conferir loadtest/apps.js
RPS_MAX=100 ./scripts/05-executar-experimento.sh cpu base calibracao   # repetir p/ memory e io
#   -> ajustar loadtest/niveis.env
tmux new -s carga
./scripts/06-rodar-todos.sh                 # ~5,5 h; ESCALA=0.5 para ~3 h
python3 analise/gerar_graficos.py resultados
```

## Estrutura adicionada

```
k8s/autoscaling/hpa/   6 HPAs  (<app>-h1-conservadora.yaml, <app>-h2-agressiva.yaml)
k8s/autoscaling/vpa/   6 VPAs  (<app>-v1-recreate.yaml,     <app>-v2-inplace.yaml)
loadtest/apps.js       requisicoes de cada aplicacao
loadtest/carga.js      perfil de carga k6 (niveis e calibracao)
loadtest/niveis.env    taxas de cada nivel por aplicacao
scripts/04-instalar-autoscalers.sh   metrics-server + VPA
scripts/05-executar-experimento.sh   um experimento (app x politica)
scripts/06-rodar-todos.sh            bateria completa
scripts/coletar_metricas.py          coleta de metricas do cluster
scripts/descobrir-endpoints.sh       lista as rotas das aplicacoes
analise/gerar_graficos.py            graficos e tabela resumo
resultados/                          dados brutos e graficos de cada experimento
```
