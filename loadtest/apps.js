// Requisicoes de cada aplicacao no teste de carga (rotas conferidas via /openapi.json).
import http from 'k6/http';
import { check } from 'k6';

const ok = (r) => r.status >= 200 && r.status < 300;
const JSON_HDR = { 'Content-Type': 'application/json' };

export const APPS = {
  // cpu_service: ranking de recomendacoes (CPU intensivo, ~120 ms por requisicao)
  cpu: {
    porta: 30001,
    executar(base) {
      const corpo = JSON.stringify({ items: 5000, dimensions: 32, top_k: 10, iterations: 1, seed: 42 });
      const r = http.post(`${base}/recommend`, corpo,
        { headers: JSON_HDR, tags: { op: 'recommend' }, timeout: '10s' });
      check(r, { 'recommend 2xx': ok });
    },
  },

  // memory_service: varredura de um dataset residente de 256 MB em memoria
  memory: {
    porta: 30002,
    executar(base) {
      const r = http.get(`${base}/cache/scan?dataset_mb=256&passes=1&mode=read&seed=42`,
        { tags: { op: 'scan' }, timeout: '10s' });
      check(r, { 'scan 2xx': ok });
    },
  },

  // io_service: grava documento de 1 MB, le pelo id e remove
  io: {
    porta: 30003,
    executar(base) {
      const w = http.post(`${base}/documents?size_mb=1`, null, { tags: { op: 'write' }, timeout: '10s' });
      if (!check(w, { 'write 2xx': ok })) return;
      const id = w.json('id');
      const r = http.get(`${base}/documents/${id}`, { tags: { op: 'read' }, timeout: '10s' });
      check(r, { 'read 2xx': ok });
      const d = http.del(`${base}/documents/${id}`, null, { tags: { op: 'delete' }, timeout: '10s' });
      check(d, { 'delete 2xx': ok });
    },
  },
};
