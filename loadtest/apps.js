// Configuracao das requisicoes de cada aplicacao usadas no teste de carga.
//
// >>> CONFIRA OS ENDPOINTS ANTES DE RODAR <<<
// Rode  ./scripts/descobrir-endpoints.sh  (ou abra http://<host>:<porta>/docs)
// e ajuste os caminhos, parametros e corpos abaixo para os das suas aplicacoes.
// Cada funcao recebe o numero da iteracao e executa as requisicoes de UMA
// operacao de usuario, marcando cada uma com a tag "op".
import http from 'k6/http';
import { check } from 'k6';

const JSON_HDR = { headers: { 'Content-Type': 'application/json' }, timeout: '10s' };
const rnd = (n) => Math.floor(Math.random() * n);

export const APPS = {
  // cpu_service: recomendacao (processamento intensivo de CPU)
  cpu: {
    porta: 30001,
    executar(base, i) {
      const r = http.get(`${base}/recommend?user_id=${rnd(1000)}&k=10`,
        { tags: { op: 'recommend' }, timeout: '10s' });
      check(r, { 'recommend 2xx': (x) => x.status >= 200 && x.status < 300 });
    },
  },

  // memory_service: catalogo mantido em buffer na memoria
  memory: {
    porta: 30002,
    executar(base, i) {
      const r = http.get(`${base}/cache/status`, { tags: { op: 'status' }, timeout: '10s' });
      check(r, { 'status 2xx': (x) => x.status >= 200 && x.status < 300 });
    },
  },

  // io_service: grava um documento, le pelo ID e remove (fluxo completo de disco)
  io: {
    porta: 30003,
    executar(base, i) {
      const corpo = JSON.stringify({ title: `doc-${i}`, content: 'x'.repeat(4096) });
      const w = http.post(`${base}/documents`, corpo, Object.assign({ tags: { op: 'write' } }, JSON_HDR));
      if (!check(w, { 'write 2xx': (x) => x.status >= 200 && x.status < 300 })) return;
      let id;
      try { id = w.json('id'); } catch (e) { return; }
      const r = http.get(`${base}/documents/${id}`, { tags: { op: 'read' }, timeout: '10s' });
      check(r, { 'read 2xx': (x) => x.status >= 200 && x.status < 300 });
      const d = http.del(`${base}/documents/${id}`, null, { tags: { op: 'delete' }, timeout: '10s' });
      check(d, { 'delete 2xx': (x) => x.status >= 200 && x.status < 300 });
    },
  },
};
