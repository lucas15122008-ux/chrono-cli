"""App Llama de mentira para os testes: responde como o servidor do llama.cpp (formato da OpenAI)."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

MODELO = "org/Modelo-Teste-9B-GGUF:Q4_K_M"  # lê imagens, usa ferramentas e raciocina
OUTRO = "org/Outro-Leve-2B-GGUF:Q8_0"  # só texto
ANTIGO = "org/Antigo-7B-GGUF:Q4_0"  # o modelo de conversa dele não sabe usar ferramentas nem raciocinar
QUEBRADO = "org/Grande-70B-GGUF:Q4_K_M"  # existe, mas o app não consegue carregar
VOZ = "org/Whisper-Base-GGUF:F16"  # de voz: fica fora da lista de modelos de conversa
TODOS = [MODELO, OUTRO, ANTIGO, QUEBRADO, VOZ]

CONTEXTO = 8192
MEMORIA = {"n_ctx": CONTEXTO, "devices": [
    {"kind": "device", "name": "MTL0", "model": 5_000_000_000, "context": 500_000_000, "compute": 300_000_000},
    {"kind": "host", "name": "Host", "model": 600_000_000, "context": 0, "compute": 0}]}  # 6,4 GB ao todo
USO = {"completion_tokens": 64, "prompt_tokens": 348, "total_tokens": 412}
TEMPOS = {"cache_n": 300, "prompt_n": 48, "prompt_ms": 400.0, "predicted_n": 64, "predicted_ms": 3200.0}
TEMPLATE_QUE_PENSA = "{%- if enable_thinking is false %}<think>\n\n</think>{%- endif %}"


class FakeLlama:
    def __init__(self):
        # Cada /v1/chat/completions usa a próxima rodada combinada, se houver: {"tool_calls": [...]}
        # (no formato do Ollama: o fake manda aos pedaços, como o llama.cpp) ou {"respostas": [...]};
        # sem rodadas, responde com self.respostas.
        self.rodadas = []
        self.respostas = ["Oi!"]
        self.pensamentos = []
        self.atraso = 0.0
        self.erro_de_contexto = False
        self.carregados = set()
        self.carregando = {}  # modelo → quando termina de carregar
        self.falhou = set()
        self.cargas = []  # os modelos pedidos em /models/load
        self.pedidos = []  # os corpos de /v1/chat/completions
        self.caminhos = []  # todos os caminhos pedidos, na ordem

    def _status(self, modelo):
        fim = self.carregando.get(modelo)
        if fim is not None and time.monotonic() >= fim:
            del self.carregando[modelo]
            if modelo == QUEBRADO:
                self.falhou.add(modelo)
            else:
                self.carregados.add(modelo)
        args = ["llama", "serve", "--ctx-size", str(CONTEXTO), "--alias", modelo]
        if modelo in self.carregados:
            return {"value": "loaded", "args": args}
        if modelo in self.carregando:
            return {"value": "loading", "args": args}
        if modelo in self.falhou:
            return {"value": "unloaded", "failed": True, "exit_code": 1, "args": args}
        return {"value": "unloaded", "args": args}

    def _entrada(self, modelo):
        status = self._status(modelo)
        memoria = {"status": "measured", "min": MEMORIA, "max": MEMORIA,
                   "effective": MEMORIA if status["value"] == "loaded" else None}
        entradas = ["text", "image"] if modelo == MODELO else ["text"]
        return {"id": modelo, "aliases": [], "tags": ["stt"] if modelo == VOZ else ["chat"], "object": "model",
                "owned_by": "llamacpp", "status": status, "memory": memoria, "context_length": 262144,
                "architecture": {"input_modalities": entradas, "output_modalities": ["text"]}}

    def __enter__(self):
        fake = self

        class Atendente(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _json(self, codigo, dados):
                corpo = json.dumps(dados).encode()
                self.send_response(codigo)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)

            def _erro(self, codigo, mensagem):
                tipo = "not_found_error" if codigo == 404 else "invalid_request_error"
                self._json(codigo, {"error": {"code": codigo, "message": mensagem, "type": tipo}})

            def do_GET(self):
                url = urlparse(self.path)
                fake.caminhos.append(url.path)
                if url.path in ("/v1/models", "/models"):
                    self._json(200, {"object": "list", "data": [fake._entrada(m) for m in TODOS]})
                elif url.path == "/props":
                    modelo = (parse_qs(url.query).get("model") or [""])[0]
                    if modelo not in TODOS:
                        self._erro(400, "model name is missing from the request")
                        return
                    fake.carregados.add(modelo)  # como no servidor de verdade: pedir o /props carrega
                    self._json(200, {
                        "chat_template": "" if modelo == ANTIGO else TEMPLATE_QUE_PENSA,
                        "chat_template_caps": {"supports_tools": modelo != ANTIGO},
                        "modalities": {"vision": modelo == MODELO, "audio": False}})
                else:
                    self._erro(404, "File Not Found")

            def do_POST(self):
                corpo = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                fake.caminhos.append(self.path)
                modelo = corpo.get("model")
                if self.path == "/models/load":
                    fake.cargas.append(modelo)
                    if modelo not in TODOS:
                        self._erro(404, "File Not Found")
                    elif modelo in fake.carregados:
                        self._erro(400, "model is already running")
                    else:
                        fake.falhou.discard(modelo)
                        fake.carregando[modelo] = time.monotonic() + 0.3
                        self._json(200, {"success": True})
                elif self.path == "/v1/chat/completions":
                    fake.pedidos.append(corpo)
                    if modelo not in TODOS:
                        self._erro(400, f"model '{modelo}' not found")
                    elif fake.erro_de_contexto:
                        self._json(400, {"error": {"code": 400, "type": "exceed_context_size_error",
                                                   "message": "the request exceeds the available context size, "
                                                              "try increasing it"}})
                    else:
                        fake.carregados.add(modelo)
                        self._transmitir(modelo)
                else:
                    self._erro(404, "File Not Found")

            def _evento(self, modelo, dados):
                dados = dict(dados, model=modelo, object="chat.completion.chunk", id="chatcmpl-teste")
                self.wfile.write(b"data: " + json.dumps(dados).encode() + b"\n\n")
                self.wfile.flush()

            def _transmitir(self, modelo):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                rodada = fake.rodadas.pop(0) if fake.rodadas else {"respostas": fake.respostas}
                deltas = [{"role": "assistant", "content": None}]
                deltas += [{"reasoning_content": t} for t in fake.pensamentos]
                for i, pedido in enumerate(rodada.get("tool_calls", [])):
                    funcao = pedido["function"]
                    argumentos = json.dumps(funcao["arguments"], ensure_ascii=False)
                    meio = len(argumentos) // 2  # os argumentos chegam em dois pedaços, como no llama.cpp
                    deltas.append({"tool_calls": [{"index": i, "id": f"id-{i}", "type": "function",
                                                   "function": {"name": funcao["name"], "arguments": argumentos[:meio]}}]})
                    deltas.append({"tool_calls": [{"index": i, "function": {"arguments": argumentos[meio:]}}]})
                deltas += [{"content": r} for r in rodada.get("respostas", [])]
                motivo = "tool_calls" if rodada.get("tool_calls") else "stop"
                try:
                    for delta in deltas:
                        time.sleep(fake.atraso)
                        self._evento(modelo, {"choices": [{"index": 0, "finish_reason": None, "delta": delta}]})
                    if rodada.get("quebrada"):
                        self.wfile.write(b"data: isto nao e json\n\n")
                    self._evento(modelo, {"choices": [{"index": 0, "finish_reason": motivo, "delta": {}}]})
                    self._evento(modelo, {"choices": [], "usage": USO, "timings": TEMPOS})
                    self.wfile.write(b"data: [DONE]\n\n")
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), Atendente)
        self.url = f"http://127.0.0.1:{self.servidor.server_port}"
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *args):
        self.servidor.shutdown()
        self.servidor.server_close()
