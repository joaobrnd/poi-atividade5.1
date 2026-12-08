// Teste de carga com k6 - taxa de chegada controlada (requisicoes/s), em niveis.
//
// Variaveis de ambiente:
//   APP        cpu | memory | io                       (obrigatoria)
//   BASE_URL   padrao http://localhost:<NodePort da app>
//   PERFIL     niveis (padrao) | calibracao
//   RPS_BAIXO, RPS_MEDIO, RPS_ALTO   iteracoes/s de cada nivel (perfil niveis)
//   RPS_MAX    taxa final da rampa (perfil calibracao)
//   ESCALA     multiplica todas as duracoes (ex.: 0.5 para um ensaio rapido)
import { APPS } from './apps.js';

const APP = __ENV.APP;
if (!APPS[APP]) throw new Error(`APP invalida: ${APP} (use cpu, memory ou io)`);
const BASE = __ENV.BASE_URL || `http://localhost:${APPS[APP].porta}`;
const ESC = parseFloat(__ENV.ESCALA || '1');
const d = (seg) => `${Math.max(1, Math.round(seg * ESC))}s`;

const baixo = parseInt(__ENV.RPS_BAIXO || '5');
const medio = parseInt(__ENV.RPS_MEDIO || '20');
const alto = parseInt(__ENV.RPS_ALTO || '40');

// Perfil em niveis (~19 min com ESCALA=1):
//   aquecimento -> BAIXO -> MEDIO -> ALTO -> volta ao BAIXO (observa a reducao)
const NIVEIS = [
  { target: baixo, duration: d(60) },   // rampa ate o nivel baixo
  { target: baixo, duration: d(180) },  // BAIXO
  { target: medio, duration: d(60) },
  { target: medio, duration: d(240) },  // MEDIO
  { target: alto, duration: d(60) },
  { target: alto, duration: d(300) },   // ALTO
  { target: baixo, duration: d(30) },
  { target: baixo, duration: d(240) },  // BAIXO de novo: scale-down do HPA / VPA
];

// Calibracao: rampa linear de 1 ate RPS_MAX em 10 min, para achar a
// capacidade de 1 pod (onde o p95 dispara ou surgem erros).
const CALIBRACAO = [
  { target: parseInt(__ENV.RPS_MAX || '100'), duration: d(600) },
];

export const options = {
  discardResponseBodies: false,
  scenarios: {
    carga: {
      executor: 'ramping-arrival-rate',
      startRate: 1,
      timeUnit: '1s',
      preAllocatedVUs: 50,
      maxVUs: 600,
      stages: (__ENV.PERFIL === 'calibracao') ? CALIBRACAO : NIVEIS,
      gracefulStop: '15s',
    },
  },
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

export default function () {
  APPS[APP].executar(BASE, __ITER);
}
