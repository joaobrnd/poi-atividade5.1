// Teste de carga k6 - taxa de chegada controlada, em niveis.
// Env: APP (cpu|memory|io), BASE_URL, PERFIL (niveis|calibracao),
//      RPS_BAIXO/MEDIO/ALTO (iteracoes/s, aceita fracao), RPS_MAX, ESCALA.
// A taxa e definida por minuto (timeUnit 1m) para aceitar valores como 0.6/s.
import { APPS } from './apps.js';

const APP = __ENV.APP;
if (!APPS[APP]) throw new Error(`APP invalida: ${APP}`);
const BASE = __ENV.BASE_URL || `http://localhost:${APPS[APP].porta}`;
const ESC = parseFloat(__ENV.ESCALA || '1');
const d = (s) => `${Math.max(1, Math.round(s * ESC))}s`;
const pm = (v, def) => Math.round(parseFloat(v || def) * 60);

const baixo = pm(__ENV.RPS_BAIXO, '5');
const medio = pm(__ENV.RPS_MEDIO, '20');
const alto = pm(__ENV.RPS_ALTO, '40');

const NIVEIS = [
  { target: baixo, duration: d(60) },  { target: baixo, duration: d(180) },  // BAIXO
  { target: medio, duration: d(60) },  { target: medio, duration: d(240) },  // MEDIO
  { target: alto, duration: d(60) },   { target: alto, duration: d(300) },   // ALTO
  { target: baixo, duration: d(30) },  { target: baixo, duration: d(240) },  // BAIXO (volta)
];
const CALIBRACAO = [{ target: pm(__ENV.RPS_MAX, '100'), duration: d(600) }];

export const options = {
  scenarios: {
    carga: {
      executor: 'ramping-arrival-rate',
      startRate: 6, timeUnit: '1m',
      preAllocatedVUs: 50, maxVUs: 600,
      stages: (__ENV.PERFIL === 'calibracao') ? CALIBRACAO : NIVEIS,
      gracefulStop: '15s',
    },
  },
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

export default function () { APPS[APP].executar(BASE); }
